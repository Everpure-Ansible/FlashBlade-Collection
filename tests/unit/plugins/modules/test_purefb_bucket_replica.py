# Copyright: (c) 2026, Everpure Ansible Team <pure-ansible-team@everpuredata.com>
# GNU General Public License v3.0+ (see COPYING.GPLv3 or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Unit tests for purefb_bucket_replica module."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import sys
import multiprocessing
import ctypes
from unittest.mock import Mock, patch, MagicMock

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

REMOTE = "arrayb"
CRED = "cred_1"
REMOTE_BUCKET = "bar"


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

    def test_main_absent_refuses_a_list_of_buckets(self):
        """No link is deleted for a list of buckets"""
        msg = _refused(
            _base_params(name="foo,bar", state="absent"), _blade(link=_link())
        )

        assert LIST_OF_NAMES in msg

    def test_main_absent_refuses_a_list_of_buckets_in_check_mode(self):
        """Check mode does not predict a delete for a list of buckets"""
        msg = _refused(
            _base_params(name="foo,bar", state="absent"),
            _blade(link=_link()),
            check_mode=True,
        )

        assert LIST_OF_NAMES in msg

    def test_main_refuses_a_bucket_pattern(self):
        """The array reads * in a name as a pattern"""
        msg = _refused(_base_params(name="fo*", paused=True), _blade(link=_link()))

        assert "Bucket fo* " + PATTERN in msg

    def test_main_absent_refuses_a_bucket_pattern(self):
        """No link is deleted for a pattern, in check mode either"""
        for check_mode in (False, True):
            msg = _refused(
                _base_params(name="fo*", state="absent"),
                _blade(link=_link()),
                check_mode=check_mode,
            )

            assert PATTERN in msg

    def test_main_refuses_a_list_of_realm_buckets(self):
        """The realm form of a name is a list or a pattern all the same"""
        blade = _realm_blade(link=_link(credential=REALM_CRED))
        msg = _refused(
            _base_params(name="realm1::foo,realm1::bar", credential=REALM_CRED), blade
        )
        assert "Bucket realm1::foo,realm1::bar " + LIST_OF_NAMES in msg

        blade = _realm_blade(link=_link(credential=REALM_CRED))
        msg = _refused(_base_params(name="realm1::fo*", state="absent"), blade)
        assert "Bucket realm1::fo* " + PATTERN in msg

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
