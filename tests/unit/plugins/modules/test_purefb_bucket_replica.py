# Copyright: (c) 2026, Everpure Ansible Team <pure-ansible-team@everpuredata.com>
# GNU General Public License v3.0+ (see COPYING.GPLv3 or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Unit tests for purefb_bucket_replica module."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import sys
import fnmatch
import importlib
import multiprocessing
import ctypes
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

from plugins.modules.purefb_bucket_replica import (
    main,
    get_unhealthy_blocked_changes,
)
from plugins.module_utils.version import LooseVersion as RealLooseVersion

MOD = "plugins.modules.purefb_bucket_replica"
REMOTE = "arrayb"
CRED = "cred_1"
REMOTE_BUCKET = "bar"


@pytest.fixture(autouse=True)
def fleet_helper():
    """Run the module with context_not_in_fleet() itself.

    module_utils is a stand-in here, and a stand-in for this helper would
    answer every refused read as an array that is not in the fleet.
    """
    common = importlib.import_module("plugins.module_utils.common")
    with patch(MOD + ".context_not_in_fleet", common.context_not_in_fleet):
        yield


def _ref(name):
    ref = Mock()
    ref.name = name
    return ref


def _bucket(name, destroyed=False):
    """A bucket as GET /buckets returns it, destroyed ones included"""
    bucket = _ref(name)
    bucket.destroyed = destroyed
    return bucket


STATUS_DETAILS = (
    "Replica link set-up issue. Please enable versioning on the target bucket."
)


def _link(paused=False, status="replicating", credential=CRED, cascading=False):
    link = Mock()
    link.paused = paused
    link.status = status
    link.status_details = STATUS_DETAILS if status == "unhealthy" else None
    link.cascading_enabled = cascading
    link.remote = _ref(REMOTE)
    link.remote_bucket = _ref(REMOTE_BUCKET)
    link.remote_credentials = _ref(REMOTE + "/" + credential)
    return link


def _response(items=None, status_code=200):
    response = Mock()
    response.status_code = status_code
    response.items = items if items is not None else []
    return response


def _base_params(**overrides):
    params = {
        "name": "foo",
        "state": "present",
        "target": None,
        "target_bucket": None,
        "paused": False,
        "cascading": None,
        "credential": None,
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


def _blade(link=None, patch_status=200):
    blade = Mock()
    blade.get_bucket_replica_links.return_value = _response([link] if link else [])
    blade.get_buckets.return_value = _response([_bucket("foo")])
    blade.get_object_store_remote_credentials.return_value = _response(
        [_ref(REMOTE + "/" + CRED)]
    )
    connection = Mock()
    connection.remote = _ref(REMOTE)
    connection.status = "connected"
    blade.get_array_connections.return_value = _response([connection])
    blade.get_targets.return_value = _response([])
    blade.patch_bucket_replica_links.return_value = _response(status_code=patch_status)
    blade.post_bucket_replica_links.return_value = _response()
    blade.delete_bucket_replica_links.return_value = _response()
    return blade


def _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version):
    """Run main() with the array answering as blade; no context / fleet"""
    mock_loose_version.return_value.__le__ = Mock(return_value=False)
    mock_ansible_module.return_value = module
    mock_get_system.return_value = blade
    try:
        main()
    except SystemExit:
        pass


class TestPurefbBucketReplica:
    """Test cases for purefb_bucket_replica module"""

    # ---------------- helper-function unit tests ----------------

    def test_blocked_changes_pause_only_is_allowed(self):
        """Pausing an unhealthy running link needs no healthy link"""
        module = Mock()
        module.params = _base_params(paused=True, credential=CRED)
        assert get_unhealthy_blocked_changes(module, _link(status="unhealthy")) == []

    def test_blocked_changes_noop_is_allowed(self):
        """A request that changes nothing is not blocked"""
        module = Mock()
        module.params = _base_params(credential=CRED)
        assert get_unhealthy_blocked_changes(module, _link(status="unhealthy")) == []

    def test_blocked_changes_resume_refused(self):
        """Resuming a paused unhealthy link is blocked"""
        module = Mock()
        module.params = _base_params(paused=False, credential=CRED)
        link = _link(paused=True, status="unhealthy")
        assert get_unhealthy_blocked_changes(module, link) == ["resume"]

    def test_blocked_changes_credential_refused(self):
        """Changing the remote credential is blocked even when pausing"""
        module = Mock()
        module.params = _base_params(paused=True, credential="cred_2")
        link = _link(status="unhealthy")
        assert get_unhealthy_blocked_changes(module, link) == ["credential"]

    def test_blocked_changes_cascading_is_not_a_change(self):
        """cascading is never sent to an existing link, so it blocks nothing"""
        module = Mock()
        module.params = _base_params(credential=CRED, cascading=True)
        link = _link(status="unhealthy")
        assert get_unhealthy_blocked_changes(module, link) == []

    def test_blocked_changes_lists_every_refused_change(self):
        """All blocked changes are named"""
        module = Mock()
        module.params = _base_params(paused=False, credential="cred_2", cascading=True)
        link = _link(paused=True, status="unhealthy")
        assert get_unhealthy_blocked_changes(module, link) == [
            "resume",
            "credential",
        ]

    # ---------------- main(): unhealthy link ----------------

    @patch("plugins.modules.purefb_bucket_replica.LooseVersion")
    @patch("plugins.modules.purefb_bucket_replica.ReferenceWritable")
    @patch("plugins.modules.purefb_bucket_replica.BucketReplicaLink")
    @patch("plugins.modules.purefb_bucket_replica.get_system")
    @patch("plugins.modules.purefb_bucket_replica.AnsibleModule")
    @patch("plugins.modules.purefb_bucket_replica.HAS_PYPURECLIENT", True)
    def test_main_pauses_unhealthy_link(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_rl,
        mock_ref,
        mock_loose_version,
    ):
        """paused=true on an unhealthy link is sent to the array"""
        module = _module(_base_params(paused=True))
        blade = _blade(link=_link(status="unhealthy"))

        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        module.fail_json.assert_not_called()
        blade.patch_bucket_replica_links.assert_called_once()
        call_kwargs = blade.patch_bucket_replica_links.call_args[1]
        assert call_kwargs["local_bucket_names"] == ["foo"]
        assert call_kwargs["remote_bucket_names"] == [REMOTE_BUCKET]
        assert call_kwargs["remote_names"] == [REMOTE]
        mock_rl.assert_called_once_with(
            paused=True,
            remote_credentials=mock_ref.return_value,
        )
        mock_ref.assert_called_once_with(name=REMOTE + "/" + CRED)
        module.exit_json.assert_called_once()
        assert module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_bucket_replica.LooseVersion")
    @patch("plugins.modules.purefb_bucket_replica.get_system")
    @patch("plugins.modules.purefb_bucket_replica.AnsibleModule")
    @patch("plugins.modules.purefb_bucket_replica.HAS_PYPURECLIENT", True)
    def test_main_pause_unhealthy_link_check_mode(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """Check mode reports the pause without a PATCH"""
        module = _module(_base_params(paused=True), check_mode=True)
        blade = _blade(link=_link(status="unhealthy"))

        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        module.fail_json.assert_not_called()
        blade.patch_bucket_replica_links.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_bucket_replica.LooseVersion")
    @patch("plugins.modules.purefb_bucket_replica.get_system")
    @patch("plugins.modules.purefb_bucket_replica.AnsibleModule")
    @patch("plugins.modules.purefb_bucket_replica.HAS_PYPURECLIENT", True)
    def test_main_unhealthy_link_rerun_is_idempotent(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """Re-applying the current settings to an unhealthy link is a no-op"""
        module = _module(_base_params(target=REMOTE, credential=CRED))
        blade = _blade(link=_link(status="unhealthy"))

        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        module.fail_json.assert_not_called()
        blade.patch_bucket_replica_links.assert_not_called()
        module.exit_json.assert_called_once()
        assert module.exit_json.call_args[1]["changed"] is False

    @patch("plugins.modules.purefb_bucket_replica.LooseVersion")
    @patch("plugins.modules.purefb_bucket_replica.get_system")
    @patch("plugins.modules.purefb_bucket_replica.AnsibleModule")
    @patch("plugins.modules.purefb_bucket_replica.HAS_PYPURECLIENT", True)
    def test_main_cascading_difference_on_unhealthy_link_is_a_warning(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """An unhealthy link is not refused for a cascading value it keeps"""
        module = _module(_base_params(cascading=True))
        blade = _blade(link=_link(status="unhealthy"))

        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        module.fail_json.assert_not_called()
        blade.patch_bucket_replica_links.assert_not_called()
        module.warn.assert_called_once()
        assert module.exit_json.call_args[1]["changed"] is False

    @patch("plugins.modules.purefb_bucket_replica.LooseVersion")
    @patch("plugins.modules.purefb_bucket_replica.get_system")
    @patch("plugins.modules.purefb_bucket_replica.AnsibleModule")
    @patch("plugins.modules.purefb_bucket_replica.HAS_PYPURECLIENT", True)
    def test_main_refuses_credential_change_on_unhealthy_link(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """A pause combined with a credential change is refused"""
        module = _module(_base_params(paused=True, credential="cred_2"))
        blade = _blade(link=_link(status="unhealthy"))

        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        blade.patch_bucket_replica_links.assert_not_called()
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "unhealthy" in msg
        assert "credential" in msg

    @patch("plugins.modules.purefb_bucket_replica.LooseVersion")
    @patch("plugins.modules.purefb_bucket_replica.get_system")
    @patch("plugins.modules.purefb_bucket_replica.AnsibleModule")
    @patch("plugins.modules.purefb_bucket_replica.HAS_PYPURECLIENT", True)
    def test_main_refuses_resume_of_unhealthy_link(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """Resuming a paused unhealthy link is refused"""
        module = _module(_base_params(paused=False))
        blade = _blade(link=_link(paused=True, status="unhealthy"))

        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        blade.patch_bucket_replica_links.assert_not_called()
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "unhealthy" in msg
        assert "resume" in msg

    @patch("plugins.modules.purefb_bucket_replica.LooseVersion")
    @patch("plugins.modules.purefb_bucket_replica.get_system")
    @patch("plugins.modules.purefb_bucket_replica.AnsibleModule")
    @patch("plugins.modules.purefb_bucket_replica.HAS_PYPURECLIENT", True)
    def test_main_deletes_unhealthy_link(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """state=absent removes an unhealthy link"""
        module = _module(_base_params(state="absent"))
        blade = _blade(link=_link(status="unhealthy"))

        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        module.fail_json.assert_not_called()
        blade.delete_bucket_replica_links.assert_called_once_with(
            remote_names=[REMOTE],
            local_bucket_names=["foo"],
            remote_bucket_names=[REMOTE_BUCKET],
        )
        assert module.exit_json.call_args[1]["changed"] is True

    # ---------------- main(): healthy link ----------------

    @patch("plugins.modules.purefb_bucket_replica.LooseVersion")
    @patch("plugins.modules.purefb_bucket_replica.BucketReplicaLink")
    @patch("plugins.modules.purefb_bucket_replica.get_system")
    @patch("plugins.modules.purefb_bucket_replica.AnsibleModule")
    @patch("plugins.modules.purefb_bucket_replica.HAS_PYPURECLIENT", True)
    def test_main_updates_healthy_link(
        self, mock_ansible_module, mock_get_system, mock_rl, mock_loose_version
    ):
        """A healthy link is paused; the update carries no cascading setting"""
        module = _module(_base_params(paused=True))
        blade = _blade(link=_link())

        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        module.fail_json.assert_not_called()
        blade.patch_bucket_replica_links.assert_called_once()
        assert "cascading_enabled" not in mock_rl.call_args[1]
        assert mock_rl.call_args[1]["paused"] is True
        module.warn.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_bucket_replica.LooseVersion")
    @patch("plugins.modules.purefb_bucket_replica.get_system")
    @patch("plugins.modules.purefb_bucket_replica.AnsibleModule")
    @patch("plugins.modules.purefb_bucket_replica.HAS_PYPURECLIENT", True)
    def test_main_healthy_link_rerun_is_idempotent(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """Re-applying the current settings to a healthy link is a no-op"""
        module = _module(_base_params(target=REMOTE, credential=CRED))
        blade = _blade(link=_link())

        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        module.fail_json.assert_not_called()
        blade.patch_bucket_replica_links.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    @patch("plugins.modules.purefb_bucket_replica.LooseVersion")
    @patch("plugins.modules.purefb_bucket_replica.get_system")
    @patch("plugins.modules.purefb_bucket_replica.AnsibleModule")
    @patch("plugins.modules.purefb_bucket_replica.HAS_PYPURECLIENT", True)
    def test_main_update_fails_on_api_error(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """A failed PATCH is surfaced via fail_json"""
        module = _module(_base_params(paused=True))
        blade = _blade(link=_link(), patch_status=400)

        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        blade.patch_bucket_replica_links.assert_called_once()
        module.fail_json.assert_called_once()
        assert (
            "Failed to update bucket replica link foo"
            in module.fail_json.call_args[1]["msg"]
        )

    @patch("plugins.modules.purefb_bucket_replica.LooseVersion")
    @patch("plugins.modules.purefb_bucket_replica.get_system")
    @patch("plugins.modules.purefb_bucket_replica.AnsibleModule")
    @patch("plugins.modules.purefb_bucket_replica.HAS_PYPURECLIENT", True)
    def test_main_pause_refused_by_array_reports_status_details(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """When the array refuses to pause an unhealthy link the details are reported"""
        module = _module(_base_params(paused=True))
        blade = _blade(link=_link(status="unhealthy"), patch_status=400)

        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        blade.patch_bucket_replica_links.assert_called_once()
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "Failed to update bucket replica link foo" in msg
        assert "Link is unhealthy: " + STATUS_DETAILS in msg

    # ---------------- main(): create / absent ----------------

    @patch("plugins.modules.purefb_bucket_replica.LooseVersion")
    @patch("plugins.modules.purefb_bucket_replica.BucketReplicaLinkPost")
    @patch("plugins.modules.purefb_bucket_replica.get_system")
    @patch("plugins.modules.purefb_bucket_replica.AnsibleModule")
    @patch("plugins.modules.purefb_bucket_replica.HAS_PYPURECLIENT", True)
    def test_main_creates_link(
        self, mock_ansible_module, mock_get_system, mock_rl_post, mock_loose_version
    ):
        """A new link is created against the connected target"""
        module = _module(
            _base_params(target=REMOTE, credential=CRED, target_bucket="Bar")
        )
        blade = _blade()

        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        module.fail_json.assert_not_called()
        blade.post_bucket_replica_links.assert_called_once()
        call_kwargs = blade.post_bucket_replica_links.call_args[1]
        assert call_kwargs["local_bucket_names"] == ["foo"]
        assert call_kwargs["remote_bucket_names"] == [REMOTE_BUCKET]
        assert call_kwargs["remote_credentials_names"] == [REMOTE + "/" + CRED]
        mock_rl_post.assert_called_once_with(cascading_enabled=False, paused=False)
        assert module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_bucket_replica.LooseVersion")
    @patch("plugins.modules.purefb_bucket_replica.get_system")
    @patch("plugins.modules.purefb_bucket_replica.AnsibleModule")
    @patch("plugins.modules.purefb_bucket_replica.HAS_PYPURECLIENT", True)
    def test_main_create_requires_target(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """Creating a link without a target fails"""
        module = _module(_base_params(credential=CRED))
        blade = _blade()

        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        blade.post_bucket_replica_links.assert_not_called()
        module.fail_json.assert_called_once()
        assert "target parameter is required" in module.fail_json.call_args[1]["msg"]

    @patch("plugins.modules.purefb_bucket_replica.LooseVersion")
    @patch("plugins.modules.purefb_bucket_replica.get_system")
    @patch("plugins.modules.purefb_bucket_replica.AnsibleModule")
    @patch("plugins.modules.purefb_bucket_replica.HAS_PYPURECLIENT", True)
    def test_main_absent_without_link_is_idempotent(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """state=absent on a missing link changes nothing"""
        module = _module(_base_params(state="absent"))
        blade = _blade()

        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        module.fail_json.assert_not_called()
        blade.delete_bucket_replica_links.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False


# ---------------- realm names, letter case and refused reads ----------------

REALM = "realm1"
REALM_BUCKET = REALM + "::foo"
REALM_CRED = REALM + "::" + CRED
NOT_SAME_REALM = "must be in the same realm"
MIXED_SCOPE_ERROR = (
    "The local realm of the bucket does not match the local realm of the "
    "realm connection."
)


def _error(message, status_code=400):
    """An error response as the SDK returns it: errors, but no items"""
    response = Mock(spec=["status_code", "errors"])
    response.status_code = status_code
    error = Mock()
    error.message = message
    response.errors = [error]
    return response


def _message(response, default="Unknown error"):
    """What get_error_message() returns for an SDK error response"""
    return response.errors[0].message


def _realm_blade(link=None):
    """The array holding bucket realm1::foo and credential realm1::cred_1"""
    blade = _blade(link=link)
    blade.get_buckets.return_value = _response([_bucket(REALM_BUCKET)])
    blade.get_object_store_remote_credentials.return_value = _response(
        [_ref(REMOTE + "/" + REALM_CRED)]
    )
    return blade


@patch("plugins.modules.purefb_bucket_replica.get_error_message", _message)
@patch("plugins.modules.purefb_bucket_replica.HAS_PYPURECLIENT", True)
@patch("plugins.modules.purefb_bucket_replica.LooseVersion")
@patch("plugins.modules.purefb_bucket_replica.BucketReplicaLinkPost")
@patch("plugins.modules.purefb_bucket_replica.ReferenceWritable")
@patch("plugins.modules.purefb_bucket_replica.BucketReplicaLink")
@patch("plugins.modules.purefb_bucket_replica.get_system")
@patch("plugins.modules.purefb_bucket_replica.AnsibleModule")
def _main(
    mock_ansible_module,
    mock_get_system,
    mock_rl,
    mock_ref,
    mock_rl_post,
    mock_loose_version,
    params=None,
    blade=None,
    check_mode=False,
):
    """Run main() against blade; return the module and the patched names"""
    module = _module(params, check_mode=check_mode)
    _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)
    mocks = {
        "get_system": mock_get_system,
        "link": mock_rl,
        "reference": mock_ref,
        "post": mock_rl_post,
    }
    return module, mocks


def _failure(module):
    """The message of the one fail_json call of a run"""
    module.fail_json.assert_called_once()
    return module.fail_json.call_args[1]["msg"]


def _no_write(blade):
    """Nothing was created, changed or deleted"""
    blade.post_bucket_replica_links.assert_not_called()
    blade.patch_bucket_replica_links.assert_not_called()
    blade.delete_bucket_replica_links.assert_not_called()


class TestPurefbBucketReplicaRealm:
    """A replica link follows the realm of its local bucket"""

    def test_realm_of(self):
        """The realm is the prefix before the last separator"""
        from plugins.modules.purefb_bucket_replica import _realm_of

        assert _realm_of("realm1::foo") == "realm1"
        assert _realm_of("foo") == ""
        assert _realm_of("realm1::cred_1") == "realm1"

    def test_main_creates_realm_link(self):
        """A realm bucket with a credential of its realm is created"""
        blade = _realm_blade()
        module, mocks = _main(
            params=_base_params(
                name=REALM_BUCKET,
                target=REMOTE,
                credential=REALM_CRED,
                target_bucket="bar",
                paused=True,
            ),
            blade=blade,
        )

        module.fail_json.assert_not_called()
        call_kwargs = blade.post_bucket_replica_links.call_args[1]
        assert call_kwargs["local_bucket_names"] == [REALM_BUCKET]
        assert call_kwargs["remote_bucket_names"] == [REMOTE_BUCKET]
        assert call_kwargs["remote_credentials_names"] == [REMOTE + "/" + REALM_CRED]
        blade.get_object_store_remote_credentials.assert_called_once_with(
            names=[REMOTE + "/" + REALM_CRED]
        )
        mocks["post"].assert_called_once_with(cascading_enabled=False, paused=True)
        assert module.exit_json.call_args[1]["changed"] is True

    def test_main_create_refuses_realm_bucket_with_array_credential(self):
        """A realm bucket and an array-level credential are never sent"""
        blade = _realm_blade()
        blade.get_object_store_remote_credentials.return_value = _response(
            [_ref(REMOTE + "/" + CRED)]
        )
        module, mocks = _main(
            params=_base_params(name=REALM_BUCKET, target=REMOTE, credential=CRED),
            blade=blade,
        )

        msg = _failure(module)
        assert NOT_SAME_REALM in msg
        assert REALM_BUCKET in msg
        assert "realm1::<credential>" in msg
        _no_write(blade)
        # decided from the names of the task, before the array is asked
        mocks["get_system"].assert_not_called()
        module.exit_json.assert_not_called()

    def test_main_create_refuses_mixed_scope_in_check_mode(self):
        """Check mode reports the refusal instead of a change"""
        blade = _realm_blade()
        module, mocks = _main(
            params=_base_params(name=REALM_BUCKET, target=REMOTE, credential=CRED),
            blade=blade,
            check_mode=True,
        )

        assert NOT_SAME_REALM in _failure(module)
        module.exit_json.assert_not_called()
        _no_write(blade)

    def test_main_create_refuses_array_bucket_with_realm_credential(self):
        """An array-level bucket and a realm credential are never sent"""
        blade = _blade()
        blade.get_object_store_remote_credentials.return_value = _response(
            [_ref(REMOTE + "/" + REALM_CRED)]
        )
        module, mocks = _main(
            params=_base_params(target=REMOTE, credential=REALM_CRED), blade=blade
        )

        msg = _failure(module)
        assert NOT_SAME_REALM in msg
        assert "realm1::<bucket>" in msg
        _no_write(blade)
        module.exit_json.assert_not_called()

    def test_main_refuses_credential_of_another_realm(self):
        """Two different realms are not the same realm"""
        blade = _realm_blade()
        module, mocks = _main(
            params=_base_params(
                name=REALM_BUCKET, target=REMOTE, credential="other::" + CRED
            ),
            blade=blade,
        )

        assert NOT_SAME_REALM in _failure(module)
        _no_write(blade)

    def test_main_update_refuses_bare_credential_on_realm_link(self):
        """A realm link is not re-pointed at an array-level credential"""
        blade = _realm_blade(link=_link(paused=True, credential=REALM_CRED))
        blade.get_object_store_remote_credentials.return_value = _response(
            [_ref(REMOTE + "/" + CRED)]
        )
        module, mocks = _main(
            params=_base_params(name=REALM_BUCKET, credential=CRED, paused=True),
            blade=blade,
        )

        assert NOT_SAME_REALM in _failure(module)
        _no_write(blade)
        module.exit_json.assert_not_called()

    def test_main_update_refuses_bare_credential_in_check_mode(self):
        """Check mode refuses the mixed pair on an existing link too"""
        blade = _realm_blade(link=_link(paused=True, credential=REALM_CRED))
        module, mocks = _main(
            params=_base_params(name=REALM_BUCKET, credential=CRED, paused=True),
            blade=blade,
            check_mode=True,
        )

        assert NOT_SAME_REALM in _failure(module)
        module.exit_json.assert_not_called()

    def test_main_realm_prefix_case_is_not_a_scope_difference(self):
        """The realm prefix is compared without regard to case"""
        blade = _realm_blade(link=_link(paused=True, credential=REALM_CRED))
        module, mocks = _main(
            params=_base_params(
                name="REALM1::foo", credential="Realm1::" + CRED, paused=True
            ),
            blade=blade,
        )

        module.fail_json.assert_not_called()
        _no_write(blade)
        assert module.exit_json.call_args[1]["changed"] is False

    def test_main_pauses_realm_link_by_name(self):
        """With only the name the credential of the link is kept"""
        blade = _realm_blade(link=_link(credential=REALM_CRED))
        module, mocks = _main(
            params=_base_params(name=REALM_BUCKET, paused=True), blade=blade
        )

        module.fail_json.assert_not_called()
        call_kwargs = blade.patch_bucket_replica_links.call_args[1]
        assert call_kwargs["local_bucket_names"] == [REALM_BUCKET]
        mocks["reference"].assert_called_once_with(name=REMOTE + "/" + REALM_CRED)
        assert module.exit_json.call_args[1]["changed"] is True

    def test_main_changes_credential_of_realm_link(self):
        """Another credential of the same realm is sent"""
        blade = _realm_blade(link=_link(paused=True, credential=REALM_CRED))
        blade.get_object_store_remote_credentials.return_value = _response(
            [_ref(REMOTE + "/" + REALM + "::cred_2")]
        )
        module, mocks = _main(
            params=_base_params(
                name=REALM_BUCKET, credential=REALM + "::cred_2", paused=True
            ),
            blade=blade,
        )

        module.fail_json.assert_not_called()
        mocks["reference"].assert_called_once_with(name=REMOTE + "/realm1::cred_2")
        assert module.exit_json.call_args[1]["changed"] is True

    def test_main_absent_ignores_the_credential(self):
        """Deleting a link needs no credential, so none is checked"""
        blade = _realm_blade(link=_link(credential=REALM_CRED))
        module, mocks = _main(
            params=_base_params(name=REALM_BUCKET, credential=CRED, state="absent"),
            blade=blade,
        )

        module.fail_json.assert_not_called()
        blade.delete_bucket_replica_links.assert_called_once_with(
            remote_names=[REMOTE],
            local_bucket_names=[REALM_BUCKET],
            remote_bucket_names=[REMOTE_BUCKET],
        )
        assert module.exit_json.call_args[1]["changed"] is True

    # ---------------- letter case ----------------

    def test_main_credential_case_is_not_drift(self):
        """A credential written in another case is the credential of the link"""
        blade = _blade(link=_link(paused=True))
        module, mocks = _main(
            params=_base_params(credential=CRED.upper(), paused=True), blade=blade
        )

        module.fail_json.assert_not_called()
        blade.patch_bucket_replica_links.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    def test_main_credential_case_keeps_the_stored_name(self):
        """Another change sends the credential as the array stores it"""
        blade = _blade(link=_link())
        module, mocks = _main(
            params=_base_params(credential=CRED.upper(), paused=True), blade=blade
        )

        module.fail_json.assert_not_called()
        blade.patch_bucket_replica_links.assert_called_once()
        mocks["reference"].assert_called_once_with(name=REMOTE + "/" + CRED)

    def test_blocked_changes_credential_case_is_not_a_change(self):
        """An unhealthy link is not refused for the case of its credential"""
        module = Mock()
        module.params = _base_params(paused=True, credential=CRED.upper())
        assert get_unhealthy_blocked_changes(module, _link(status="unhealthy")) == []

    def test_main_target_case_is_ignored(self):
        """A target written in another case is the connected target"""
        blade = _blade()
        module, mocks = _main(
            params=_base_params(
                target=REMOTE.upper(), credential=CRED, target_bucket="bar"
            ),
            blade=blade,
        )

        module.fail_json.assert_not_called()
        blade.get_object_store_remote_credentials.assert_called_once_with(
            names=[REMOTE + "/" + CRED]
        )
        blade.post_bucket_replica_links.assert_called_once()

    def test_main_s3_target_case_is_ignored(self):
        """The same holds for an S3 target"""
        blade = _blade()
        blade.get_array_connections.return_value = _response([])
        target = _ref("s3target")
        target.status = "connected"
        blade.get_targets.return_value = _response([target])
        blade.get_object_store_remote_credentials.return_value = _response(
            [_ref("s3target/" + CRED)]
        )
        module, mocks = _main(
            params=_base_params(target="S3Target", credential=CRED), blade=blade
        )

        module.fail_json.assert_not_called()
        call_kwargs = blade.post_bucket_replica_links.call_args[1]
        assert call_kwargs["remote_credentials_names"] == ["s3target/" + CRED]

    # ---------------- reads that do not answer 200 ----------------

    def test_main_create_failure_reports_the_array_error(self):
        """A refused create carries the reason the array gave"""
        blade = _realm_blade()
        blade.post_bucket_replica_links.return_value = _error(MIXED_SCOPE_ERROR)
        module, mocks = _main(
            params=_base_params(
                name=REALM_BUCKET, target=REMOTE, credential=REALM_CRED
            ),
            blade=blade,
        )

        msg = _failure(module)
        assert "Failed to create bucket replica link realm1::foo." in msg
        assert MIXED_SCOPE_ERROR in msg

    def test_main_absent_missing_bucket_is_unchanged(self):
        """A bucket that does not exist has no link to delete"""
        blade = _blade()
        blade.get_bucket_replica_links.return_value = _error("Bucket does not exist.")
        module, mocks = _main(params=_base_params(state="absent"), blade=blade)

        module.fail_json.assert_not_called()
        _no_write(blade)
        assert module.exit_json.call_args[1]["changed"] is False

    def test_main_refused_link_read_is_reported(self):
        """A refused read of the link is not read as no link"""
        blade = _blade()
        blade.get_bucket_replica_links.return_value = _error("Operation not permitted.")
        module, mocks = _main(params=_base_params(state="absent"), blade=blade)

        msg = _failure(module)
        assert "Failed to get replica link of bucket foo." in msg
        assert "Operation not permitted." in msg
        _no_write(blade)
        module.exit_json.assert_not_called()

    def test_main_missing_bucket(self):
        """A bucket the array does not know is reported as missing"""
        blade = _blade()
        blade.get_bucket_replica_links.return_value = _error("Bucket does not exist.")
        blade.get_buckets.return_value = _error("Bucket does not exist.")
        module, mocks = _main(
            params=_base_params(target=REMOTE, credential=CRED), blade=blade
        )

        assert _failure(module) == "Selected local bucket foo does not exist."
        _no_write(blade)

    def test_main_refused_bucket_read_is_reported(self):
        """A refused read of the bucket is not read as a missing bucket"""
        blade = _blade()
        blade.get_buckets.return_value = _error("Operation not permitted.")
        module, mocks = _main(
            params=_base_params(target=REMOTE, credential=CRED), blade=blade
        )

        msg = _failure(module)
        assert "Failed to get bucket foo." in msg
        assert "Operation not permitted." in msg
        _no_write(blade)

    def test_main_missing_credential(self):
        """A credential the array does not know is reported as missing"""
        blade = _blade()
        blade.get_object_store_remote_credentials.return_value = _error(
            "Remote credentials does not exist."
        )
        module, mocks = _main(
            params=_base_params(target=REMOTE, credential=CRED), blade=blade
        )

        assert _failure(module) == (
            "Selected remote credential cred_1 does not exist for target arrayb."
        )
        _no_write(blade)

    def test_main_refused_credential_read_is_reported(self):
        """A refused read of the credential is not read as a missing one"""
        blade = _blade()
        blade.get_object_store_remote_credentials.return_value = _error(
            "Operation not permitted."
        )
        module, mocks = _main(
            params=_base_params(target=REMOTE, credential=CRED), blade=blade
        )

        msg = _failure(module)
        assert "Failed to get remote credential arrayb/cred_1." in msg
        assert "Operation not permitted." in msg
        _no_write(blade)

    def test_main_refused_array_connections_read_is_reported(self):
        """A refused read of the array connections fails with its message"""
        blade = _blade()
        blade.get_array_connections.return_value = _error("Operation not permitted.")
        module, mocks = _main(
            params=_base_params(target=REMOTE, credential=CRED), blade=blade
        )

        msg = _failure(module)
        assert "Failed to get array connections." in msg
        assert "Operation not permitted." in msg
        _no_write(blade)

    def test_main_refused_targets_read_is_reported(self):
        """A refused read of the targets fails with its message"""
        blade = _blade()
        blade.get_array_connections.return_value = _response([])
        blade.get_targets.return_value = _error("Operation not permitted.")
        module, mocks = _main(
            params=_base_params(target=REMOTE, credential=CRED), blade=blade
        )

        msg = _failure(module)
        assert "Failed to get targets." in msg
        assert "Operation not permitted." in msg
        _no_write(blade)

    # ---------------- destroyed bucket ----------------

    def test_main_create_refuses_destroyed_bucket(self):
        """No link is sent for a destroyed bucket"""
        blade = _blade()
        blade.get_buckets.return_value = _response([_bucket("foo", destroyed=True)])
        module, mocks = _main(
            params=_base_params(target=REMOTE, credential=CRED), blade=blade
        )

        assert _failure(module).startswith("Selected local bucket foo is destroyed.")
        _no_write(blade)
        module.exit_json.assert_not_called()

    def test_main_create_refuses_destroyed_bucket_in_check_mode(self):
        """Check mode reports the refusal instead of a change"""
        blade = _realm_blade()
        blade.get_buckets.return_value = _response(
            [_bucket(REALM_BUCKET, destroyed=True)]
        )
        module, mocks = _main(
            params=_base_params(
                name=REALM_BUCKET, target=REMOTE, credential=REALM_CRED
            ),
            blade=blade,
            check_mode=True,
        )

        assert _failure(module).startswith(
            "Selected local bucket realm1::foo is destroyed."
        )
        _no_write(blade)
        module.exit_json.assert_not_called()

    def test_main_existing_link_of_destroyed_bucket_is_still_managed(self):
        """Only a new link is refused for a destroyed bucket"""
        blade = _blade(link=_link())
        blade.get_buckets.return_value = _response([_bucket("foo", destroyed=True)])
        module, mocks = _main(params=_base_params(paused=True), blade=blade)

        module.fail_json.assert_not_called()
        blade.patch_bucket_replica_links.assert_called_once()
        assert module.exit_json.call_args[1]["changed"] is True

    # ---------------- names the array does not return ----------------

    def test_same_name(self):
        """Names are compared without regard to case; no name matches no name"""
        from plugins.modules.purefb_bucket_replica import _same_name

        assert _same_name("Realm1", "realm1")
        assert _same_name("", "")
        assert not _same_name("realm1", "")
        assert not _same_name(None, "arrayb")
        assert not _same_name("arrayb", None)

    def test_main_connection_without_a_name_is_no_match(self):
        """A connection returned without a remote name is passed over"""
        blade = _blade()
        nameless = Mock()
        nameless.remote = _ref(None)
        nameless.status = "connected"
        connection = Mock()
        connection.remote = _ref(REMOTE)
        connection.status = "connected"
        blade.get_array_connections.return_value = _response([nameless, connection])
        module, mocks = _main(
            params=_base_params(target=REMOTE, credential=CRED, target_bucket="bar"),
            blade=blade,
        )

        module.fail_json.assert_not_called()
        blade.post_bucket_replica_links.assert_called_once()


# ---------------- one bucket and one credential per task ----------------

LIST_OF_NAMES = "is a list of names"
PATTERN = "is a pattern"


def _refused(params, blade, check_mode=False):
    """Run a task that must be refused from its names; return the message"""
    module, mocks = _main(params=params, blade=blade, check_mode=check_mode)
    msg = _failure(module)
    # decided from the names of the task, before the array is asked
    mocks["get_system"].assert_not_called()
    blade.get_bucket_replica_links.assert_not_called()
    _no_write(blade)
    module.exit_json.assert_not_called()
    return msg


LIST_OR_PATTERN = "the array reads a comma as a separator of names and * as a pattern"
EMPTY = "it is empty"
CONTROL = "it holds a control character"


def _no_name(option, value, reason):
    """The warning of the collection for a value that is no name"""
    return "{0} {1!r} is not the name of one object: {2}. Nothing was removed.".format(
        option, value, reason
    )


def _settled(params, blade, check_mode=False):
    """Run a delete that its names settle; return the warning

    Nothing can have the name, so the task ends with no change before the
    array is contacted.
    """
    module, mocks = _main(params=params, blade=blade, check_mode=check_mode)
    module.fail_json.assert_not_called()
    module.exit_json.assert_called_once_with(changed=False)
    module.warn.assert_called_once()
    mocks["get_system"].assert_not_called()
    assert blade.mock_calls == []
    return module.warn.call_args[0][0]


class TestPurefbBucketReplicaOneName:
    """A task manages the replica link of one bucket"""

    def test_main_refuses_a_list_of_buckets(self):
        """The array reads a comma as the separator of a list of names"""
        msg = _refused(
            _base_params(name="foo,bar", target=REMOTE, credential=CRED),
            _blade(link=_link()),
        )

        assert "Bucket foo,bar " + LIST_OF_NAMES in msg

    def test_main_refuses_a_list_of_buckets_in_check_mode(self):
        """Check mode reports the refusal, not a change"""
        msg = _refused(
            _base_params(name="foo,bar", paused=True),
            _blade(link=_link()),
            check_mode=True,
        )

        assert LIST_OF_NAMES in msg

    def test_main_absent_deletes_nothing_for_a_list_of_buckets(self):
        """No bucket has such a name, so there is no link to delete"""
        warning = _settled(
            _base_params(name="foo,bar", state="absent"), _blade(link=_link())
        )

        assert warning == _no_name("name", "foo,bar", LIST_OR_PATTERN)

    def test_main_absent_deletes_nothing_for_a_list_of_buckets_in_check_mode(self):
        """Check mode does not predict a delete for a list of buckets"""
        warning = _settled(
            _base_params(name="foo,bar", state="absent"),
            _blade(link=_link()),
            check_mode=True,
        )

        assert warning == _no_name("name", "foo,bar", LIST_OR_PATTERN)

    def test_main_refuses_a_bucket_pattern(self):
        """The array reads * in a name as a pattern"""
        msg = _refused(_base_params(name="fo*", paused=True), _blade(link=_link()))

        assert "Bucket fo* " + PATTERN in msg

    def test_main_absent_deletes_nothing_for_a_bucket_pattern(self):
        """No link is deleted for a pattern, in check mode either"""
        for check_mode in (False, True):
            warning = _settled(
                _base_params(name="fo*", state="absent"),
                _blade(link=_link()),
                check_mode=check_mode,
            )

            assert warning == _no_name("name", "fo*", LIST_OR_PATTERN)

    def test_main_refuses_a_list_of_realm_buckets(self):
        """The realm form of a name is a list or a pattern all the same"""
        blade = _realm_blade(link=_link(credential=REALM_CRED))
        msg = _refused(
            _base_params(name="realm1::foo,realm1::bar", credential=REALM_CRED), blade
        )
        assert "Bucket realm1::foo,realm1::bar " + LIST_OF_NAMES in msg

        blade = _realm_blade(link=_link(credential=REALM_CRED))
        msg = _refused(_base_params(name="realm1::fo*", paused=True), blade)
        assert "Bucket realm1::fo* " + PATTERN in msg

        blade = _realm_blade(link=_link(credential=REALM_CRED))
        warning = _settled(_base_params(name="realm1::fo*", state="absent"), blade)
        assert warning == _no_name("name", "realm1::fo*", LIST_OR_PATTERN)

    def test_main_refuses_a_leading_or_trailing_comma(self):
        """A comma anywhere in the name makes a list"""
        for name in (",foo", "foo,"):
            msg = _refused(_base_params(name=name, paused=True), _blade(link=_link()))

            assert LIST_OF_NAMES in msg

    def test_main_refuses_a_list_of_credentials(self):
        """A replica link uses one remote credential"""
        msg = _refused(
            _base_params(target=REMOTE, credential="cred_1,cred_2"), _blade()
        )

        assert "Remote credential cred_1,cred_2 " + LIST_OF_NAMES in msg

    def test_main_refuses_a_credential_pattern(self):
        """A pattern would pick a credential the task did not name"""
        for check_mode in (False, True):
            msg = _refused(
                _base_params(target=REMOTE, credential="cred*"),
                _blade(),
                check_mode=check_mode,
            )

            assert "Remote credential cred* " + PATTERN in msg

    def test_main_refuses_a_credential_pattern_on_an_existing_link(self):
        """The credential of a link is not changed to a pattern or a list"""
        blade = _realm_blade(link=_link(paused=True, credential=REALM_CRED))
        msg = _refused(
            _base_params(name=REALM_BUCKET, credential="realm1::cred*", paused=True),
            blade,
        )
        assert PATTERN in msg

        blade = _blade(link=_link(paused=True))
        msg = _refused(_base_params(credential="cred_1,cred_2", paused=True), blade)
        assert LIST_OF_NAMES in msg

    def test_main_absent_ignores_a_credential_list(self):
        """Deleting a link reads no credential, so none is checked"""
        blade = _blade(link=_link())
        module, mocks = _main(
            params=_base_params(credential="cred_1,cred_2", state="absent"),
            blade=blade,
        )

        module.fail_json.assert_not_called()
        blade.delete_bucket_replica_links.assert_called_once()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_main_one_name_is_not_refused(self):
        """A single bucket and a single credential pass, with their realm"""
        blade = _blade(link=_link())
        module, mocks = _main(
            params=_base_params(target=REMOTE, credential=CRED), blade=blade
        )
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

        blade = _realm_blade(link=_link(credential=REALM_CRED))
        module, mocks = _main(
            params=_base_params(name=REALM_BUCKET, credential=REALM_CRED), blade=blade
        )
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False


# ---------------- cascading is set when the link is created ----------------


def _warning(module):
    """The text of the one warning of a run"""
    module.warn.assert_called_once()
    return module.warn.call_args[0][0]


class TestPurefbBucketReplicaCascading:
    """cascading is create-only: a different value later is a warning"""

    @patch("plugins.modules.purefb_bucket_replica.purefb_argument_spec")
    @patch("plugins.modules.purefb_bucket_replica.LooseVersion")
    @patch("plugins.modules.purefb_bucket_replica.get_system")
    @patch("plugins.modules.purefb_bucket_replica.AnsibleModule")
    @patch("plugins.modules.purefb_bucket_replica.HAS_PYPURECLIENT", True)
    def test_cascading_has_no_default(
        self, mock_ansible_module, mock_get_system, mock_loose_version, mock_spec
    ):
        """An omitted cascading says nothing about an existing link"""
        mock_spec.return_value = {}
        module = _module(_base_params(state="absent"))

        _run(module, _blade(), mock_ansible_module, mock_get_system, mock_loose_version)

        argument_spec = mock_ansible_module.call_args[0][0]
        assert argument_spec["cascading"] == {"type": "bool"}

    def test_main_create_without_cascading_does_not_cascade(self):
        """A new link is created without cascading unless the task asks"""
        blade = _blade()
        module, mocks = _main(
            params=_base_params(target=REMOTE, credential=CRED, paused=True),
            blade=blade,
        )

        module.fail_json.assert_not_called()
        mocks["post"].assert_called_once_with(cascading_enabled=False, paused=True)
        module.warn.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_main_create_with_cascading(self):
        """cascading is sent when the link is created"""
        for wanted in (True, False):
            blade = _blade()
            module, mocks = _main(
                params=_base_params(target=REMOTE, credential=CRED, cascading=wanted),
                blade=blade,
            )

            module.fail_json.assert_not_called()
            mocks["post"].assert_called_once_with(
                cascading_enabled=wanted, paused=False
            )
            module.warn.assert_not_called()

    def test_main_cascading_true_on_a_link_without_it_is_a_warning(self):
        """Nothing is sent and nothing is reported as changed"""
        blade = _blade(link=_link())
        module, mocks = _main(
            params=_base_params(target=REMOTE, credential=CRED, cascading=True),
            blade=blade,
        )

        module.fail_json.assert_not_called()
        _no_write(blade)
        warning = _warning(module)
        assert "cascading" in warning
        assert "bucket foo keeps cascading disabled" in warning
        assert module.exit_json.call_args[1]["changed"] is False

    def test_main_cascading_false_on_a_cascading_link_is_a_warning(self):
        """The other direction is a warning as well"""
        blade = _blade(link=_link(cascading=True))
        module, mocks = _main(params=_base_params(cascading=False), blade=blade)

        module.fail_json.assert_not_called()
        _no_write(blade)
        assert "bucket foo keeps cascading enabled" in _warning(module)
        assert module.exit_json.call_args[1]["changed"] is False

    def test_main_cascading_difference_in_check_mode(self):
        """Check mode predicts no change, with the same warning"""
        blade = _blade(link=_link())
        module, mocks = _main(
            params=_base_params(cascading=True), blade=blade, check_mode=True
        )

        module.fail_json.assert_not_called()
        _no_write(blade)
        assert "keeps cascading disabled" in _warning(module)
        assert module.exit_json.call_args[1]["changed"] is False

    def test_main_cascading_omitted_on_a_cascading_link(self):
        """A task that does not give cascading leaves a cascading link alone"""
        blade = _blade(link=_link(cascading=True))
        module, mocks = _main(
            params=_base_params(target=REMOTE, credential=CRED), blade=blade
        )

        module.fail_json.assert_not_called()
        _no_write(blade)
        module.warn.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    def test_main_cascading_equal_is_silent(self):
        """The value the link already has is neither a change nor a warning"""
        for current in (True, False):
            blade = _blade(link=_link(cascading=current))
            module, mocks = _main(params=_base_params(cascading=current), blade=blade)

            module.fail_json.assert_not_called()
            _no_write(blade)
            module.warn.assert_not_called()
            assert module.exit_json.call_args[1]["changed"] is False

    def test_main_pause_with_a_cascading_difference(self):
        """The pause is sent without a cascading setting, and the task warns"""
        blade = _blade(link=_link())
        module, mocks = _main(
            params=_base_params(paused=True, cascading=True), blade=blade
        )

        module.fail_json.assert_not_called()
        blade.patch_bucket_replica_links.assert_called_once()
        mocks["link"].assert_called_once_with(
            paused=True, remote_credentials=mocks["reference"].return_value
        )
        mocks["reference"].assert_called_once_with(name=REMOTE + "/" + CRED)
        assert "keeps cascading disabled" in _warning(module)
        assert module.exit_json.call_args[1]["changed"] is True

    def test_main_realm_link_cascading_difference_is_a_warning(self):
        """A link of a realm bucket follows the same rule"""
        blade = _realm_blade(link=_link(credential=REALM_CRED, cascading=True))
        module, mocks = _main(
            params=_base_params(
                name=REALM_BUCKET, credential=REALM_CRED, cascading=False
            ),
            blade=blade,
        )

        module.fail_json.assert_not_called()
        _no_write(blade)
        assert "bucket realm1::foo keeps cascading enabled" in _warning(module)
        assert module.exit_json.call_args[1]["changed"] is False

    def test_main_resume_of_unhealthy_link_names_only_the_resume(self):
        """A cascading difference is not one of the refused changes"""
        blade = _blade(link=_link(paused=True, status="unhealthy"))
        module, mocks = _main(
            params=_base_params(paused=False, cascading=True), blade=blade
        )

        msg = _failure(module)
        assert msg.endswith("refused change(s): resume")
        _no_write(blade)

    def test_main_absent_ignores_cascading(self):
        """Deleting a link gives no cascading warning"""
        blade = _blade(link=_link())
        module, mocks = _main(
            params=_base_params(state="absent", cascading=True), blade=blade
        )

        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        blade.delete_bucket_replica_links.assert_called_once()

    @patch("plugins.modules.purefb_bucket_replica.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_bucket_replica.LooseVersion")
    @patch("plugins.modules.purefb_bucket_replica.ReferenceWritable")
    @patch("plugins.modules.purefb_bucket_replica.BucketReplicaLink")
    @patch("plugins.modules.purefb_bucket_replica.get_system")
    @patch("plugins.modules.purefb_bucket_replica.AnsibleModule")
    def test_main_update_with_a_fleet_context_carries_no_cascading(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_rl,
        mock_ref,
        mock_loose_version,
    ):
        """The update sent for a fleet member holds no cascading setting either"""
        mock_loose_version.return_value.__le__ = Mock(return_value=True)
        module = _module(_base_params(paused=True, cascading=True, context="array2"))
        blade = _blade(link=_link())
        mock_ansible_module.return_value = module
        mock_get_system.return_value = blade
        try:
            with patch(MOD + ".get_rest_api_version", return_value="2.30"):
                main()
        except SystemExit:
            pass

        module.fail_json.assert_not_called()
        blade.patch_bucket_replica_links.assert_called_once()
        call_kwargs = blade.patch_bucket_replica_links.call_args[1]
        assert call_kwargs["context_names"] == ["array2"]
        mock_rl.assert_called_once_with(
            paused=True, remote_credentials=mock_ref.return_value
        )
        assert "keeps cascading disabled" in _warning(module)
        assert module.exit_json.call_args[1]["changed"] is True

    def test_main_link_without_a_cascading_value_does_not_cascade(self):
        """A link the array returns without the setting counts as not cascading"""
        blade = _blade(link=_link(cascading=None))
        module, mocks = _main(params=_base_params(cascading=False), blade=blade)

        module.fail_json.assert_not_called()
        _no_write(blade)
        module.warn.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

        blade = _blade(link=_link(cascading=None))
        module, mocks = _main(params=_base_params(cascading=True), blade=blade)

        module.fail_json.assert_not_called()
        _no_write(blade)
        assert "keeps cascading disabled" in _warning(module)
        assert module.exit_json.call_args[1]["changed"] is False


# ---------------- the link of the task: one link for each target ----------------

S3_TARGET = "s3target"
S3_BUCKET = "s3bar"
MORE_THAN_ONE = "has replica links to more than one target"


def _link_to(remote, remote_bucket, credential=CRED, **settings):
    """A replica link of bucket foo to the given remote"""
    link = _link(credential=credential, **settings)
    link.remote = _ref(remote)
    link.remote_bucket = _ref(remote_bucket)
    link.remote_credentials = _ref(remote + "/" + credential)
    return link


def _array_link(**settings):
    return _link_to(REMOTE, REMOTE_BUCKET, **settings)


def _s3_link(**settings):
    return _link_to(S3_TARGET, S3_BUCKET, **settings)


def _targets_blade(links):
    """The array with connected array arrayb and connected S3 target s3target

    The read of the replica links of a bucket answers with every link of
    the bucket, in the order the array keeps them. Each target has the
    remote credentials cred_1 and cred_2.
    """
    blade = _blade()
    blade.get_bucket_replica_links.return_value = _response(links)
    target = _ref(S3_TARGET)
    target.status = "connected"
    blade.get_targets.return_value = _response([target])
    blade.get_object_store_remote_credentials.side_effect = (
        lambda names, **kwargs: _response([_ref(names[0])])
    )
    return blade


class TestPurefbBucketReplicaTarget:
    """target selects the replica link of the task"""

    def test_main_absent_deletes_the_link_to_the_target(self):
        """The link to the named target is deleted, not the first link"""
        blade = _targets_blade([_array_link(), _s3_link()])
        module, mocks = _main(
            params=_base_params(state="absent", target=S3_TARGET), blade=blade
        )

        module.fail_json.assert_not_called()
        blade.delete_bucket_replica_links.assert_called_once_with(
            remote_names=[S3_TARGET],
            local_bucket_names=["foo"],
            remote_bucket_names=[S3_BUCKET],
        )
        assert module.exit_json.call_args[1]["changed"] is True

    def test_main_absent_for_a_target_without_a_link_is_unchanged(self):
        """A bucket linked to another target only has nothing to delete"""
        blade = _targets_blade([_array_link()])
        module, mocks = _main(
            params=_base_params(state="absent", target=S3_TARGET), blade=blade
        )

        module.fail_json.assert_not_called()
        _no_write(blade)
        assert module.exit_json.call_args[1]["changed"] is False

    def test_main_absent_for_a_target_without_a_link_in_check_mode(self):
        """Check mode predicts no change for it either"""
        blade = _targets_blade([_array_link()])
        module, mocks = _main(
            params=_base_params(state="absent", target=S3_TARGET),
            blade=blade,
            check_mode=True,
        )

        module.fail_json.assert_not_called()
        _no_write(blade)
        assert module.exit_json.call_args[1]["changed"] is False

    def test_main_absent_without_any_link_and_a_target_is_unchanged(self):
        """A bucket without a link stays unchanged when a target is named"""
        blade = _targets_blade([])
        module, mocks = _main(
            params=_base_params(state="absent", target=S3_TARGET), blade=blade
        )

        module.fail_json.assert_not_called()
        _no_write(blade)
        assert module.exit_json.call_args[1]["changed"] is False

    def test_main_second_target_creates_a_second_link(self):
        """A linked bucket gets a new link to a target it is not linked to"""
        blade = _targets_blade([_array_link()])
        module, mocks = _main(
            params=_base_params(
                target=S3_TARGET, target_bucket=S3_BUCKET, credential=CRED
            ),
            blade=blade,
        )

        module.fail_json.assert_not_called()
        blade.patch_bucket_replica_links.assert_not_called()
        blade.delete_bucket_replica_links.assert_not_called()
        blade.get_object_store_remote_credentials.assert_called_once_with(
            names=[S3_TARGET + "/" + CRED]
        )
        blade.post_bucket_replica_links.assert_called_once_with(
            local_bucket_names=["foo"],
            remote_bucket_names=[S3_BUCKET],
            remote_credentials_names=[S3_TARGET + "/" + CRED],
            bucket_replica_link=mocks["post"].return_value,
        )
        assert module.exit_json.call_args[1]["changed"] is True

    def test_main_second_target_in_check_mode(self):
        """Check mode predicts the new link and sends nothing"""
        blade = _targets_blade([_array_link()])
        module, mocks = _main(
            params=_base_params(
                target=S3_TARGET, target_bucket=S3_BUCKET, credential=CRED
            ),
            blade=blade,
            check_mode=True,
        )

        module.fail_json.assert_not_called()
        _no_write(blade)
        assert module.exit_json.call_args[1]["changed"] is True

    def test_main_second_target_needs_its_own_credential(self):
        """The credential of another link is not borrowed for a new link"""
        blade = _targets_blade([_array_link()])
        module, mocks = _main(params=_base_params(target=S3_TARGET), blade=blade)

        msg = _failure(module)
        assert "credential parameter is required" in msg
        _no_write(blade)

    def test_main_second_target_not_connected(self):
        """A target that is not connected is refused as before"""
        blade = _targets_blade([_array_link()])
        module, mocks = _main(
            params=_base_params(target="s3other", credential=CRED), blade=blade
        )

        assert _failure(module) == "Selected target s3other is not connected."
        _no_write(blade)

    def test_main_pauses_the_link_to_the_target(self):
        """A change is sent for the link to the named target"""
        blade = _targets_blade([_array_link(), _s3_link()])
        module, mocks = _main(
            params=_base_params(target=S3_TARGET, paused=True), blade=blade
        )

        module.fail_json.assert_not_called()
        blade.patch_bucket_replica_links.assert_called_once_with(
            local_bucket_names=["foo"],
            remote_bucket_names=[S3_BUCKET],
            remote_names=[S3_TARGET],
            bucket_replica_link=mocks["link"].return_value,
        )
        mocks["link"].assert_called_once_with(
            paused=True, remote_credentials=mocks["reference"].return_value
        )
        mocks["reference"].assert_called_once_with(name=S3_TARGET + "/" + CRED)
        assert module.exit_json.call_args[1]["changed"] is True

    def test_main_changes_the_credential_of_the_link_to_the_target(self):
        """The new credential is one of the named target"""
        blade = _targets_blade([_array_link(), _s3_link()])
        module, mocks = _main(
            params=_base_params(target=S3_TARGET, credential="cred_2"), blade=blade
        )

        module.fail_json.assert_not_called()
        call_kwargs = blade.patch_bucket_replica_links.call_args[1]
        assert call_kwargs["remote_names"] == [S3_TARGET]
        assert call_kwargs["remote_bucket_names"] == [S3_BUCKET]
        mocks["reference"].assert_called_once_with(name=S3_TARGET + "/cred_2")
        assert module.exit_json.call_args[1]["changed"] is True

    def test_main_link_to_the_target_rerun_is_idempotent(self):
        """The settings of the named link decide, not those of another link"""
        blade = _targets_blade([_array_link(), _s3_link(paused=True)])
        module, mocks = _main(
            params=_base_params(target=S3_TARGET, credential=CRED, paused=True),
            blade=blade,
        )

        module.fail_json.assert_not_called()
        _no_write(blade)
        assert module.exit_json.call_args[1]["changed"] is False

    def test_main_first_target_of_two_is_still_managed(self):
        """Naming the target of the first link manages the first link"""
        blade = _targets_blade([_array_link(), _s3_link()])
        module, mocks = _main(
            params=_base_params(target=REMOTE, paused=True), blade=blade
        )

        module.fail_json.assert_not_called()
        call_kwargs = blade.patch_bucket_replica_links.call_args[1]
        assert call_kwargs["remote_names"] == [REMOTE]
        assert call_kwargs["remote_bucket_names"] == [REMOTE_BUCKET]
        assert module.exit_json.call_args[1]["changed"] is True

    def test_main_target_case_selects_the_existing_link(self):
        """A target in another case is the target of the existing link"""
        blade = _targets_blade([_array_link(), _s3_link()])
        module, mocks = _main(
            params=_base_params(target="S3Target", credential=CRED), blade=blade
        )

        module.fail_json.assert_not_called()
        _no_write(blade)
        assert module.exit_json.call_args[1]["changed"] is False

    def test_main_absent_target_case_selects_the_existing_link(self):
        """The same holds when the link is deleted"""
        blade = _targets_blade([_array_link(), _s3_link()])
        module, mocks = _main(
            params=_base_params(state="absent", target="S3Target"), blade=blade
        )

        module.fail_json.assert_not_called()
        call_kwargs = blade.delete_bucket_replica_links.call_args[1]
        assert call_kwargs["remote_names"] == [S3_TARGET]
        assert call_kwargs["remote_bucket_names"] == [S3_BUCKET]

    def test_main_unhealthy_other_link_does_not_block_the_named_link(self):
        """Only the state of the named link can refuse a resume"""
        blade = _targets_blade(
            [_array_link(paused=True, status="unhealthy"), _s3_link(paused=True)]
        )
        module, mocks = _main(
            params=_base_params(target=S3_TARGET, paused=False), blade=blade
        )

        module.fail_json.assert_not_called()
        call_kwargs = blade.patch_bucket_replica_links.call_args[1]
        assert call_kwargs["remote_names"] == [S3_TARGET]
        mocks["link"].assert_called_once_with(
            paused=False, remote_credentials=mocks["reference"].return_value
        )

    def test_main_cascading_warning_is_about_the_named_link(self):
        """cascading is compared with the named link"""
        blade = _targets_blade([_array_link(), _s3_link(cascading=True)])
        module, mocks = _main(
            params=_base_params(target=S3_TARGET, cascading=True), blade=blade
        )

        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        _no_write(blade)
        assert module.exit_json.call_args[1]["changed"] is False

    def test_main_two_links_without_a_target_is_refused(self):
        """Without a target nothing says which of two links is meant"""
        blade = _targets_blade([_array_link(), _s3_link()])
        module, mocks = _main(params=_base_params(paused=True), blade=blade)

        msg = _failure(module)
        assert MORE_THAN_ONE in msg
        assert "(" + REMOTE + ", " + S3_TARGET + ")" in msg
        assert "target parameter" in msg
        _no_write(blade)
        module.exit_json.assert_not_called()

    def test_main_two_links_without_a_target_in_check_mode(self):
        """Check mode refuses it with the same message"""
        blade = _targets_blade([_array_link(), _s3_link()])
        module, mocks = _main(
            params=_base_params(paused=True), blade=blade, check_mode=True
        )

        assert MORE_THAN_ONE in _failure(module)
        module.exit_json.assert_not_called()

    def test_main_absent_two_links_without_a_target_is_refused(self):
        """Neither link is deleted when the task does not say which"""
        blade = _targets_blade([_array_link(), _s3_link()])
        for check_mode in (True, False):
            module, mocks = _main(
                params=_base_params(state="absent"),
                blade=blade,
                check_mode=check_mode,
            )

            assert MORE_THAN_ONE in _failure(module)
            _no_write(blade)
            module.exit_json.assert_not_called()

    def test_main_one_link_without_a_target_is_managed(self):
        """The only link of a bucket needs no target, whatever its target is"""
        blade = _targets_blade([_s3_link()])
        module, mocks = _main(params=_base_params(paused=True), blade=blade)

        module.fail_json.assert_not_called()
        call_kwargs = blade.patch_bucket_replica_links.call_args[1]
        assert call_kwargs["remote_names"] == [S3_TARGET]
        mocks["reference"].assert_called_once_with(name=S3_TARGET + "/" + CRED)

        blade = _targets_blade([_s3_link()])
        module, mocks = _main(params=_base_params(state="absent"), blade=blade)

        module.fail_json.assert_not_called()
        blade.delete_bucket_replica_links.assert_called_once_with(
            remote_names=[S3_TARGET],
            local_bucket_names=["foo"],
            remote_bucket_names=[S3_BUCKET],
        )

    def test_main_refused_link_read_with_a_target_is_reported(self):
        """A refused read is reported when a target is named, too"""
        blade = _targets_blade([])
        blade.get_bucket_replica_links.return_value = _error("Operation not permitted.")
        module, mocks = _main(
            params=_base_params(state="absent", target=S3_TARGET), blade=blade
        )

        msg = _failure(module)
        assert "Failed to get replica link of bucket foo." in msg
        assert "Operation not permitted." in msg
        _no_write(blade)

    @patch("plugins.modules.purefb_bucket_replica.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_bucket_replica.LooseVersion")
    @patch("plugins.modules.purefb_bucket_replica.get_system")
    @patch("plugins.modules.purefb_bucket_replica.AnsibleModule")
    def test_main_absent_with_a_fleet_context_deletes_the_link_to_the_target(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """The link of a fleet member is selected by its target as well"""
        mock_loose_version.return_value.__le__ = Mock(return_value=True)
        module = _module(
            _base_params(state="absent", target=S3_TARGET, context="array2")
        )
        blade = _targets_blade([_array_link(), _s3_link()])
        mock_ansible_module.return_value = module
        mock_get_system.return_value = blade
        try:
            with patch(MOD + ".get_rest_api_version", return_value="2.30"):
                main()
        except SystemExit:
            pass

        module.fail_json.assert_not_called()
        blade.get_bucket_replica_links.assert_called_once_with(
            local_bucket_names=["foo"], context_names=["array2"]
        )
        blade.delete_bucket_replica_links.assert_called_once_with(
            remote_names=[S3_TARGET],
            local_bucket_names=["foo"],
            remote_bucket_names=[S3_BUCKET],
            context_names=["array2"],
        )
        assert module.exit_json.call_args[1]["changed"] is True


# ---------------- a delete reports ok for what is not, or cannot be, there ----------------

NOT_IN_FLEET = "Cannot find array in fleet"
NO_PARAMETER = "Missing or invalid parameter."
NO_BUCKET = "Bucket does not exist."
# A name that no bucket can have, and why.
NO_BUCKET_NAMES = [
    ("foo,bar", LIST_OR_PATTERN),
    ("foo,", LIST_OR_PATTERN),
    (",foo", LIST_OR_PATTERN),
    ("fo*", LIST_OR_PATTERN),
    ("*", LIST_OR_PATTERN),
    ("realm1::fo*", LIST_OR_PATTERN),
    ("realm1::foo,realm1::bar", LIST_OR_PATTERN),
    ("", EMPTY),
    ("   ", EMPTY),
    ("foo\nbar", CONTROL),
]
# A name that passes as a whole although its realm or its bucket is empty.
NO_BUCKET_PARTS = [
    ("::foo", "realm of name", "", EMPTY),
    (" ::foo", "realm of name", " ", EMPTY),
    ("realm1::", "bucket of name", "", EMPTY),
    ("realm1::  ", "bucket of name", "  ", EMPTY),
]


def _stored_link(local_bucket, remote=REMOTE, remote_bucket=REMOTE_BUCKET):
    """A replica link as the array returns it, with its local bucket"""
    link = _link_to(remote, remote_bucket)
    link.local_bucket = _ref(local_bucket)
    return link


def _links_array(links, buckets=("foo",), fleet=("array1",)):
    """A blade that reads the replica links of a bucket as the array does

    The read takes a comma as the separator of a list of names, ignoring an
    empty entry, and * as a pattern; it ignores letter case and the blanks
    around a name. A bucket that does not exist is answered with 400, an
    empty name with the answer for a missing parameter and a context that
    is not in the fleet with the answer for that.
    """
    blade = _blade()

    def _get(local_bucket_names=None, **kwargs):
        context = kwargs.get("context_names")
        if context and context[0] not in fleet:
            return _error(NOT_IN_FLEET)
        wanted = [
            name.strip().lower() for name in ",".join(local_bucket_names).split(",")
        ]
        wanted = [name for name in wanted if name]
        if not wanted:
            return _error(NO_PARAMETER)
        known = [
            bucket
            for bucket in buckets
            if [name for name in wanted if fnmatch.fnmatchcase(bucket.lower(), name)]
        ]
        if not known:
            return _error(NO_BUCKET)
        return _response([link for link in links if link.local_bucket.name in known])

    blade.get_bucket_replica_links.side_effect = _get
    blade.get_fleets.return_value = _response([])
    return blade


def _array_main(params, blade, check_mode=False, context_api=False):
    """Run main() with the messages of the stand-in array

    context_api says whether the array takes a fleet context (REST 2.17).
    Returns the module and the get_system() stand-in.
    """
    module = _module(params, check_mode=check_mode)
    with patch(MOD + ".HAS_PYPURECLIENT", True), patch(
        MOD + ".AnsibleModule", return_value=module
    ), patch(MOD + ".get_system", return_value=blade) as get_system, patch(
        MOD + ".LooseVersion"
    ) as mock_loose_version, patch(
        MOD + ".get_error_message", _message
    ), patch(
        MOD + ".get_rest_api_version",
        return_value="2.30" if context_api else "2.16",
    ):
        mock_loose_version.return_value.__le__ = Mock(return_value=context_api)
        try:
            main()
        except SystemExit:
            pass
    return module, get_system


class TestPurefbBucketReplicaAbsent:
    """state=absent reports ok for a link that is not, or cannot be, there"""

    def test_module_runs_with_the_name_helpers_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        for helper in ("absent_unless_one_object_name", "same_object_name"):
            assert getattr(sys.modules[MOD], helper) is getattr(real_common, helper)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name, reason", NO_BUCKET_NAMES)
    def test_name_of_no_bucket_ends_the_delete_unchanged(
        self, name, reason, check_mode
    ):
        blade = _links_array(
            [_stored_link("foo"), _stored_link("bar")], buckets=("foo", "bar")
        )
        module, get_system = _array_main(
            _base_params(name=name, state="absent"), blade, check_mode=check_mode
        )
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once_with(_no_name("name", name, reason))
        get_system.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name, option, value, reason", NO_BUCKET_PARTS)
    def test_realm_or_bucket_of_no_name_ends_the_delete_unchanged(
        self, name, option, value, reason, check_mode
    ):
        blade = _links_array([_stored_link("foo")])
        module, get_system = _array_main(
            _base_params(name=name, state="absent"), blade, check_mode=check_mode
        )
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once_with(_no_name(option, value, reason))
        get_system.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "target, reason",
        [
            ("arrayb,s3target", LIST_OR_PATTERN),
            ("arrayb,", LIST_OR_PATTERN),
            ("array*", LIST_OR_PATTERN),
            ("  ", EMPTY),
            ("arrayb\ns3target", CONTROL),
        ],
    )
    def test_target_of_no_name_ends_the_delete_unchanged(
        self, target, reason, check_mode
    ):
        blade = _links_array([_stored_link("foo")])
        module, get_system = _array_main(
            _base_params(state="absent", target=target), blade, check_mode=check_mode
        )
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once_with(_no_name("target", target, reason))
        get_system.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("target", [None, ""])
    def test_empty_target_is_a_target_that_is_not_given(self, target):
        blade = _links_array([_stored_link("foo")])
        module, _get_system = _array_main(
            _base_params(state="absent", target=target), blade
        )
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        blade.delete_bucket_replica_links.assert_called_once_with(
            remote_names=[REMOTE],
            local_bucket_names=["foo"],
            remote_bucket_names=[REMOTE_BUCKET],
        )
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["fo*", "foo,", "*"])
    def test_pattern_or_list_that_matches_one_bucket_deletes_nothing(
        self, name, check_mode
    ):
        """The read would answer with the link of the one bucket; it is not asked"""
        blade = _links_array([_stored_link("foo")])
        module, _get_system = _array_main(
            _base_params(name=name, state="absent"), blade, check_mode=check_mode
        )
        assert module.exit_json.call_args[1]["changed"] is False
        _no_write(blade)

    @pytest.mark.parametrize("name", ["foo,bar", "fo*"])
    def test_only_a_delete_is_settled_by_its_name(self, name):
        """state=present refuses such a name, as before"""
        blade = _links_array([_stored_link("foo")])
        module, get_system = _array_main(
            _base_params(name=name, paused=True), blade, check_mode=True
        )
        module.warn.assert_not_called()
        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once()
        get_system.assert_not_called()

    @pytest.mark.parametrize("name", ["", "realm1::"])
    def test_present_sends_an_empty_name_to_the_array_as_before(self, name):
        blade = _links_array([_stored_link("foo")])
        module, _get_system = _array_main(
            _base_params(name=name, paused=True), blade, check_mode=True
        )
        module.warn.assert_not_called()
        blade.get_bucket_replica_links.assert_called_once_with(
            local_bucket_names=[name]
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "name, target",
        [("baz", None), ("realm1::baz", None), ("foo", "s3target"), ("bar", None)],
        ids=["no_bucket", "no_realm_bucket", "no_link_to_target", "no_link"],
    )
    def test_missing_bucket_or_link_is_unchanged_without_a_warning(
        self, name, target, check_mode
    ):
        blade = _links_array([_stored_link("foo")], buckets=("foo", "bar"))
        module, _get_system = _array_main(
            _base_params(name=name, state="absent", target=target),
            blade,
            check_mode=check_mode,
        )
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        _no_write(blade)

    @pytest.mark.parametrize(
        "name, stored",
        [
            ("  foo ", "foo"),
            ("FOO", "foo"),
            (" realm1::foo ", "Realm1::foo"),
        ],
    )
    def test_link_is_deleted_under_the_stored_name_of_its_bucket(self, name, stored):
        """Another letter case and blanks around the name are the same bucket"""
        blade = _links_array([_stored_link(stored)], buckets=(stored,))
        module, _get_system = _array_main(
            _base_params(name=name, state="absent"), blade
        )
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        blade.delete_bucket_replica_links.assert_called_once_with(
            remote_names=[REMOTE],
            local_bucket_names=[stored],
            remote_bucket_names=[REMOTE_BUCKET],
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_link_that_names_its_bucket_in_another_form_keeps_the_task_name(self):
        """A link of a realm bucket reported under the bare bucket name is not
        deleted under that name, which a bucket of the array can have"""
        blade = _blade(link=_stored_link("foo"))
        module, _get_system = _array_main(
            _base_params(name="realm1::foo", state="absent"), blade
        )
        module.fail_json.assert_not_called()
        blade.delete_bucket_replica_links.assert_called_once_with(
            remote_names=[REMOTE],
            local_bucket_names=["realm1::foo"],
            remote_bucket_names=[REMOTE_BUCKET],
        )

    @pytest.mark.parametrize("target", [" arrayb ", " ArrayB", "S3TARGET  "])
    def test_link_to_a_target_named_with_blanks_is_deleted(self, target):
        """Blanks around the target are not part of its name"""
        links = [_stored_link("foo"), _stored_link("foo", S3_TARGET, S3_BUCKET)]
        blade = _links_array(links)
        stored = [link for link in links if link.remote.name == target.strip().lower()][
            0
        ]
        module, _get_system = _array_main(
            _base_params(state="absent", target=target), blade
        )
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        blade.delete_bucket_replica_links.assert_called_once_with(
            remote_names=[stored.remote.name],
            local_bucket_names=["foo"],
            remote_bucket_names=[stored.remote_bucket.name],
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_present_reads_a_target_with_blanks_as_before(self):
        blade = _links_array([_stored_link("foo")])
        module, _get_system = _array_main(
            _base_params(target=" arrayb ", credential=CRED), blade
        )
        module.exit_json.assert_not_called()
        assert _failure(module) == "Selected target  arrayb  is not connected."
        _no_write(blade)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "task",
        [{"state": "absent"}, {"paused": True}],
        ids=["absent", "present"],
    )
    def test_context_that_is_not_in_the_fleet_fails(self, task, check_mode):
        blade = _links_array([_stored_link("foo")])
        module, _get_system = _array_main(
            _base_params(context="array9", **task),
            blade,
            check_mode=check_mode,
            context_api=True,
        )
        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg="Array array9 named in context is not in the fleet. "
            "Error: Cannot find array in fleet"
        )
        _no_write(blade)

    def test_context_that_is_in_the_fleet_reaches_the_delete(self):
        blade = _links_array([_stored_link("foo")])
        module, _get_system = _array_main(
            _base_params(context="array1", state="absent"), blade, context_api=True
        )
        module.fail_json.assert_not_called()
        blade.delete_bucket_replica_links.assert_called_once_with(
            remote_names=[REMOTE],
            local_bucket_names=["foo"],
            remote_bucket_names=[REMOTE_BUCKET],
            context_names=["array1"],
        )

    @pytest.mark.parametrize("context", ["", "array1"])
    def test_any_other_refused_read_is_still_a_failure(self, context):
        """What the array holds is not known, so the delete cannot say absent"""
        blade = _links_array([_stored_link("foo")])
        blade.get_bucket_replica_links.side_effect = None
        blade.get_bucket_replica_links.return_value = _error(
            "Operation not permitted.", 403
        )
        module, _get_system = _array_main(
            _base_params(context=context, state="absent"), blade, context_api=True
        )
        module.exit_json.assert_not_called()
        assert _failure(module) == (
            "Failed to get replica link of bucket foo. "
            "Error: Operation not permitted."
        )
        _no_write(blade)


# ---------------- every request goes to the array of the context ----------------


def _request_contexts(blade):
    """The context of every request of a run, None for a request without one"""
    return [kwargs.get("context_names") for _name, _args, kwargs in blade.mock_calls]


def _every_request_runs(context):
    """Run tasks that between them send every request of the module

    Returns the blades of the runs: a new link to an array and to an S3
    target, a paused link, and a deleted link.
    """
    blades = []
    for task, links in [
        ({"target": REMOTE, "credential": CRED}, []),
        ({"target": S3_TARGET, "credential": CRED}, []),
        ({"paused": True}, [_stored_link("foo")]),
        ({"state": "absent"}, [_stored_link("foo")]),
    ]:
        blade = _links_array(links, fleet=("array1",))
        target = _ref(S3_TARGET)
        target.status = "connected"
        blade.get_targets.return_value = _response([target])
        blade.get_object_store_remote_credentials.side_effect = (
            lambda names, **kwargs: _response([_ref(names[0])])
        )
        module, _get_system = _array_main(
            _base_params(context=context, **task), blade, context_api=True
        )
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True
        blades.append(blade)
    return blades


class TestPurefbBucketReplicaContext:
    """A task with a context sends every request to the array it names"""

    def test_every_request_carries_the_context(self):
        sent = set()
        for blade in _every_request_runs("array1"):
            contexts = _request_contexts(blade)
            assert contexts == [["array1"]] * len(contexts)
            sent.update(name for name, _args, _kwargs in blade.mock_calls)

        # no request of the module is left out
        assert sent == {
            "get_bucket_replica_links",
            "get_buckets",
            "get_array_connections",
            "get_targets",
            "get_object_store_remote_credentials",
            "post_bucket_replica_links",
            "patch_bucket_replica_links",
            "delete_bucket_replica_links",
        }

    def test_no_request_carries_a_context_without_one(self):
        for blade in _every_request_runs(""):
            blade.get_fleets.assert_called_once_with()
            contexts = _request_contexts(blade)
            assert contexts == [None] * len(contexts)


# ---------------- a context on an array without fleets ----------------

NO_FLEET = (
    "Array {0} named in context is not in the fleet. Error: Purity//FB on "
    "array array1 (REST API version {1}) has no fleets, which start with "
    "REST API version 2.17."
)
# Tasks that between them send every request of the module, with the
# replica links of bucket foo before the task and the requests that change
# the array: a new link to an array and to an S3 target, a paused link, a
# link with another remote credential and a deleted link.
VERSION_TASKS = [
    ({"target": REMOTE, "credential": CRED}, False, ["post_bucket_replica_links"]),
    ({"target": S3_TARGET, "credential": CRED}, False, ["post_bucket_replica_links"]),
    ({"paused": True}, True, ["patch_bucket_replica_links"]),
    ({"credential": "cred_2"}, True, ["patch_bucket_replica_links"]),
    ({"state": "absent"}, True, ["delete_bucket_replica_links"]),
    ({"state": "absent"}, False, []),
]
VERSION_TASK_IDS = [
    "new_link",
    "new_link_to_s3_target",
    "pause",
    "credential",
    "delete",
    "nothing_to_delete",
]


def _write_names(blade):
    """The requests of a run that are no read, in the order they were sent"""
    return [
        name for name, _args, _kwargs in blade.mock_calls if not name.startswith("get_")
    ]


def _run_at(task, linked, context, api_version="2.16", check_mode=False):
    """Run a task on array1 at a REST version, with the versions compared

    Returns the module and the blade. The name of the array is read with
    get_arrays(), which no other request of these runs uses.
    """
    blade = _links_array([_stored_link("foo")] if linked else [])
    target = _ref(S3_TARGET)
    target.status = "connected"
    blade.get_targets.return_value = _response([target])
    blade.get_object_store_remote_credentials.side_effect = (
        lambda names, **kwargs: _response([_ref(names[0])])
    )
    blade.get_arrays.return_value = _response([_ref("array1")])
    module = _module(_base_params(context=context, **task), check_mode=check_mode)
    with patch(MOD + ".HAS_PYPURECLIENT", True), patch(
        MOD + ".AnsibleModule", return_value=module
    ), patch(MOD + ".get_system", return_value=blade), patch(
        MOD + ".LooseVersion", RealLooseVersion
    ), patch(
        MOD + ".get_error_message", _message
    ), patch(
        MOD + ".get_rest_api_version", return_value=api_version
    ):
        try:
            main()
        except SystemExit:
            pass
    return module, blade


class TestPurefbBucketReplicaContextWithoutFleets:
    """Below REST 2.17 an array has no fleets and no request carries a context

    Every request of the task is carried out on the array that receives it.
    A context that names that array asks for just that. A context that names
    another array fails the task, whatever its state and in check mode,
    before the replica link is read and before anything is written.
    """

    def test_module_runs_with_the_check_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        assert (
            sys.modules[MOD].fail_if_context_without_fleet
            is real_common.fail_if_context_without_fleet
        )

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("api_version", ["2.15", "2.16"])
    @pytest.mark.parametrize("context", ["array2", "array1,array2", "fleet1"])
    @pytest.mark.parametrize(
        "task, linked, writes", VERSION_TASKS, ids=VERSION_TASK_IDS
    )
    def test_context_that_names_another_array_fails_before_any_request(
        self, task, linked, writes, context, api_version, check_mode
    ):
        module, blade = _run_at(task, linked, context, api_version, check_mode)
        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg=NO_FLEET.format(context, api_version)
        )
        # the replica link was not read: only the name of the array
        assert blade.mock_calls == [call.get_arrays()]

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("context", ["array1", "ARRAY1", " array1 "])
    @pytest.mark.parametrize(
        "task, linked, writes", VERSION_TASKS, ids=VERSION_TASK_IDS
    )
    def test_context_that_names_the_array_itself_is_carried_out_on_it(
        self, task, linked, writes, context, check_mode
    ):
        """What the same task sends without a context, after one read of
        the name of the array"""
        module, blade = _run_at(task, linked, context, check_mode=check_mode)
        plain, twin = _run_at(task, linked, "", check_mode=check_mode)
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args == plain.exit_json.call_args
        assert module.exit_json.call_args[1]["changed"] is bool(writes)
        assert blade.mock_calls == [call.get_arrays()] + twin.mock_calls
        assert _write_names(blade) == ([] if check_mode else writes)
        assert twin.get_arrays.call_count == 0
        assert set(_request_contexts(blade)) == {None}

    @pytest.mark.parametrize("api_version", ["2.15", "2.16", "2.17", "2.30"])
    @pytest.mark.parametrize(
        "task, linked, writes", VERSION_TASKS, ids=VERSION_TASK_IDS
    )
    def test_task_without_a_context_does_not_read_the_name_of_the_array(
        self, task, linked, writes, api_version
    ):
        module, blade = _run_at(task, linked, "", api_version)
        module.fail_json.assert_not_called()
        assert blade.get_arrays.call_count == 0
        assert _write_names(blade) == writes
        assert set(_request_contexts(blade)) == {None}

    @pytest.mark.parametrize("api_version", ["2.17", "2.24", "2.30"])
    @pytest.mark.parametrize(
        "task, linked, writes", VERSION_TASKS, ids=VERSION_TASK_IDS
    )
    def test_array_with_fleets_is_left_to_answer_for_the_context(
        self, task, linked, writes, api_version
    ):
        """Unchanged: from REST 2.17 every request carries the context and
        the name of the array is not read for it"""
        module, blade = _run_at(task, linked, "array1", api_version)
        module.fail_json.assert_not_called()
        assert blade.get_arrays.call_count == 0
        assert _write_names(blade) == writes
        contexts = _request_contexts(blade)
        assert contexts == [["array1"]] * len(contexts)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("state", ["present", "absent"])
    @pytest.mark.parametrize(
        "answer, detail",
        [
            (_error("Operation not permitted.", 403), "Operation not permitted."),
            (_response([]), "The array returned no name."),
        ],
        ids=["refused", "empty"],
    )
    def test_name_of_the_array_that_cannot_be_read_fails_the_task(
        self, answer, detail, state, check_mode
    ):
        blade = _links_array([_stored_link("foo")])
        blade.get_arrays.return_value = answer
        module = _module(
            _base_params(context="array2", state=state), check_mode=check_mode
        )
        with patch(MOD + ".HAS_PYPURECLIENT", True), patch(
            MOD + ".AnsibleModule", return_value=module
        ), patch(MOD + ".get_system", return_value=blade), patch(
            MOD + ".LooseVersion", RealLooseVersion
        ), patch(
            MOD + ".get_rest_api_version", return_value="2.16"
        ):
            try:
                main()
            except SystemExit:
                pass
        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg="Failed to read the name of the array, which context array2 is "
            "compared with. Error: " + detail
        )
        assert blade.mock_calls == [call.get_arrays()]

    @pytest.mark.parametrize("state", ["present", "absent"])
    def test_name_that_is_no_bucket_is_settled_before_the_context(self, state):
        """Unchanged: what the name of the task alone decides comes before
        the array is contacted"""
        blade = _links_array([_stored_link("foo")])
        module = _module(_base_params(context="array2", state=state, name="fo*"))
        with patch(MOD + ".HAS_PYPURECLIENT", True), patch(
            MOD + ".AnsibleModule", return_value=module
        ), patch(MOD + ".get_system", return_value=blade) as get_system, patch(
            MOD + ".LooseVersion", RealLooseVersion
        ), patch(
            MOD + ".get_rest_api_version", return_value="2.16"
        ):
            try:
                main()
            except SystemExit:
                pass
        get_system.assert_not_called()
        assert blade.mock_calls == []
