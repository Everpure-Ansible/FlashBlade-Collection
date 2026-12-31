# Copyright: (c) 2026, Everpure Ansible Team <pure-ansible-team@everpuredata.com>
# GNU General Public License v3.0+ (see COPYING.GPLv3 or https://www.gnu.org/licenses/gpl-3.0.txt)

"""The callers of the shared reads, run with the shared helpers as they are.

The unit tests of a module replace module_utils with stand-ins, so they do
not show what the module does with the helpers themselves. Here main() of
the callers of get_filesystem() runs with the real get_system(),
get_rest_api_version(), get_filesystem() and get_error_message(); only the
SDK client is a stand-in, which answers as the array does.
"""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import sys
from contextlib import ExitStack
from unittest.mock import MagicMock, Mock, patch

import pytest

from plugins.module_utils import common as shared_common
from plugins.module_utils import purefb as shared_purefb
from plugins.module_utils.version import LooseVersion as RealLooseVersion

# Mock external dependencies before importing the modules
sys.modules["pypureclient"] = MagicMock()
sys.modules["pypureclient.flashblade"] = MagicMock()
sys.modules["urllib3"] = MagicMock()
sys.modules["distro"] = MagicMock()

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

from plugins.modules import purefb_fs, purefb_groupquota, purefb_userquota

MODULES = {
    "purefb_fs": purefb_fs,
    "purefb_userquota": purefb_userquota,
    "purefb_groupquota": purefb_groupquota,
}
# A task of each caller for filesystem fs1
TASKS = {
    "purefb_fs": {"name": "fs1", "size": "1G"},
    "purefb_userquota": {"name": "fs1", "uid": "5001", "quota": "1G"},
    "purefb_groupquota": {"name": "fs1", "gid": "5001", "quota": "1G"},
}
CALLERS = pytest.mark.parametrize("caller", sorted(MODULES))
QUOTA_CALLERS = pytest.mark.parametrize(
    "caller", ["purefb_groupquota", "purefb_userquota"]
)
VERSIONS = ["1.0", "2.0", "2.15", "2.16", "2.17", "2.30"]
VERSIONS_FAILED = "Failed to read the REST API versions of the FlashBlade. Error: "
NO_FS = "File system does not exist."
NO_MATCH = "File system was not found."
NO_ARRAY = "Cannot find array in fleet"


class ApiError:
    """One error of an answer, as the SDK models it."""

    def __init__(self, context, message):
        self.context = context
        self.message = message


class ErrorResponse:
    """An answer that is not 200, as the SDK models it: errors and no items."""

    def __init__(self, status_code, errors):
        self.status_code = status_code
        self.errors = errors
        self.headers = None


class ValidResponse:
    """An answer with status 200, as the SDK models it: items and no errors."""

    def __init__(self, items):
        self.status_code = 200
        self.items = iter(items)
        self.total_item_count = len(items)
        self.headers = None


def refused(status_code, message, context=None):
    """The answer of the array to a request it refuses."""
    return ErrorResponse(status_code, [ApiError(context, message)])


class Client:
    """Stands in for the SDK client of an array that is not in a fleet.

    ``file_systems`` answers the read by name and ``listing`` the read by
    filter. Every request is recorded. A request that is no read fails the
    test: none of the tasks here may write.
    """

    def __init__(self, file_systems, listing=None, versions=None):
        self.requests = []
        self._file_systems = file_systems
        self._listing = file_systems if listing is None else listing
        self._versions = versions

    def get_versions(self):
        self.requests.append(("get_versions", {}))
        return self._versions or ValidResponse(VERSIONS)

    def get_file_systems(self, **kwargs):
        self.requests.append(("get_file_systems", kwargs))
        return self._listing if "filter" in kwargs else self._file_systems

    def get_fleets(self):
        return ValidResponse([])

    def get_quotas_users(self, **kwargs):
        self.requests.append(("get_quotas_users", kwargs))
        return ValidResponse([])

    def get_quotas_groups(self, **kwargs):
        self.requests.append(("get_quotas_groups", kwargs))
        return ValidResponse([])

    def file_system_reads(self):
        return [kwargs for name, kwargs in self.requests if name == "get_file_systems"]


def run(caller, client, check_mode=True, **task):
    """Run main() of a caller for a task; returns the module of the task."""
    module_under_test = MODULES[caller]
    params = dict(TASKS[caller], fb_url="array1.example.com", api_token="T-token")
    params.update(task)
    made = []

    def ansible_module(argument_spec, **kwargs):
        module = Mock()
        module.params = {}
        for option, spec in argument_spec.items():
            default = spec.get("default")
            if spec.get("type") == "bool" and isinstance(default, str):
                default = default == "true"
            module.params[option] = default
        module.params.update(params)
        module.check_mode = check_mode
        module.fail_json.side_effect = SystemExit("fail_json called")
        module.exit_json.side_effect = SystemExit("exit_json called")
        made.append(module)
        return module

    with ExitStack() as stack:
        for name, real in (
            ("AnsibleModule", Mock(side_effect=ansible_module)),
            ("purefb_argument_spec", shared_purefb.purefb_argument_spec),
            ("get_system", shared_purefb.get_system),
            ("get_rest_api_version", shared_common.get_rest_api_version),
            ("get_filesystem", shared_common.get_filesystem),
            ("get_error_message", shared_common.get_error_message),
            ("LooseVersion", RealLooseVersion),
        ):
            stack.enter_context(patch.object(module_under_test, name, real))
        if hasattr(module_under_test, "HAS_PYPURECLIENT"):
            stack.enter_context(
                patch.object(module_under_test, "HAS_PYPURECLIENT", True)
            )
        stack.enter_context(
            patch.object(shared_common, "LooseVersion", RealLooseVersion)
        )
        stack.enter_context(patch.object(shared_purefb, "HAS_PYPURECLIENT", True))
        stack.enter_context(
            patch.object(shared_purefb, "environ", Mock(get=Mock(return_value=None)))
        )
        stack.enter_context(
            patch.object(
                shared_purefb, "flashblade", Mock(Client=Mock(return_value=client))
            )
        )
        try:
            module_under_test.main()
        except SystemExit:
            pass
    return made[0]


def failure(module):
    """The message the task failed with."""
    module.exit_json.assert_not_called()
    module.fail_json.assert_called_once()
    return module.fail_json.call_args[1]["msg"]


def result(module):
    """What the task that did not fail reports."""
    module.fail_json.assert_not_called()
    module.exit_json.assert_called_once()
    return module.exit_json.call_args[1]


class TestVersionsRead:
    """The read of the REST versions, through the client of get_system()."""

    @CALLERS
    @pytest.mark.parametrize("check_mode", [True, False])
    def test_refused_versions_read_fails_the_task(self, caller, check_mode):
        """No traceback: the task fails with the reason, in check mode too."""
        client = Client(
            refused(400, NO_FS, "fs1"),
            versions=refused(503, "Services are restarting."),
        )
        module = run(caller, client, check_mode=check_mode)
        assert failure(module) == VERSIONS_FAILED + "Services are restarting."
        assert client.requests == [("get_versions", {})]

    @CALLERS
    def test_versions_read_without_a_message_is_not_none(self, caller):
        """An error without a message is reported as an unknown error."""
        client = Client(
            refused(400, NO_FS, "fs1"),
            versions=ErrorResponse(403, [ApiError(None, None)]),
        )
        assert failure(run(caller, client)) == VERSIONS_FAILED + "Unknown error"


class TestFilesystemRead:
    """What each caller of get_filesystem() does with the answers of the array."""

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_absent_for_a_missing_filesystem_is_unchanged(self, check_mode):
        """state=absent for a filesystem that is not there changes nothing."""
        client = Client(refused(400, NO_FS, "fs1"))
        module = run("purefb_fs", client, check_mode=check_mode, state="absent")
        assert result(module) == {"changed": False}
        assert client.file_system_reads() == [{"names": ["fs1"]}]

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_absent_for_a_pattern_without_a_match_is_unchanged(self, check_mode):
        """state=absent for a name that matches nothing changes nothing."""
        client = Client(refused(400, NO_MATCH, "fs*"), listing=ValidResponse([]))
        module = run(
            "purefb_fs", client, check_mode=check_mode, name="fs*", state="absent"
        )
        assert result(module) == {"changed": False}

    @QUOTA_CALLERS
    def test_quota_of_a_missing_filesystem_fails(self, caller):
        """A quota needs its filesystem: the task says that it does not exist."""
        client = Client(refused(400, NO_FS, "fs1"))
        module = run(caller, client, state="present")
        assert failure(module) == "Filesystem fs1 does not exist."
        assert client.file_system_reads() == [{"names": ["fs1"]}]

    @QUOTA_CALLERS
    @pytest.mark.parametrize("check_mode", [True, False])
    def test_absent_quota_of_a_missing_filesystem_is_unchanged(
        self, caller, check_mode
    ):
        """A filesystem that does not exist has no quota to delete."""
        client = Client(refused(400, NO_FS, "fs1"))
        module = run(caller, client, check_mode=check_mode, state="absent")
        assert result(module) == {"changed": False}
        module.warn.assert_not_called()
        assert client.file_system_reads() == [{"names": ["fs1"]}]
        assert not [request for request in client.requests if "quotas" in request[0]]

    @QUOTA_CALLERS
    @pytest.mark.parametrize("check_mode", [True, False])
    def test_absent_quota_fails_when_the_filesystem_read_is_refused(
        self, caller, check_mode
    ):
        """A refused read is no proof that the filesystem is not there."""
        client = Client(refused(403, "Operation not permitted.", "fs1"))
        module = run(caller, client, check_mode=check_mode, state="absent")
        assert failure(module) == (
            "Failed to read filesystem fs1. Error: Operation not permitted."
        )
        assert not [request for request in client.requests if "quotas" in request[0]]

    @QUOTA_CALLERS
    def test_quota_on_a_filesystem_that_is_there(self, caller):
        """The filesystem is read once by name and the quota is looked up."""
        client = Client(ValidResponse([Mock(destroyed=False)]))
        module = run(caller, client)
        assert result(module) == {"changed": True}
        assert client.file_system_reads() == [{"names": ["fs1"]}]

    @CALLERS
    @pytest.mark.parametrize("state", ["present", "absent"])
    @pytest.mark.parametrize("check_mode", [True, False])
    def test_context_not_in_the_fleet_fails_the_task(self, caller, state, check_mode):
        """Every state fails and says that the array named is not in the fleet."""
        client = Client(refused(400, NO_ARRAY, "array9"))
        module = run(
            caller, client, check_mode=check_mode, state=state, context="array9"
        )
        assert failure(module) == (
            "Array array9 named in context is not in the fleet. "
            "Error: Cannot find array in fleet"
        )
        assert client.file_system_reads() == [
            {"names": ["fs1"], "context_names": ["array9"]}
        ]

    @CALLERS
    @pytest.mark.parametrize("state", ["present", "absent"])
    @pytest.mark.parametrize("check_mode", [True, False])
    def test_refused_read_fails_the_task(self, caller, state, check_mode):
        """A refusal is not taken for a filesystem that does not exist."""
        client = Client(refused(503, "Services are restarting."))
        module = run(
            caller, client, check_mode=check_mode, state=state, context="array2"
        )
        assert failure(module) == (
            "Failed to read filesystem fs1. Error: Services are restarting."
        )
        assert client.file_system_reads() == [
            {"names": ["fs1"], "context_names": ["array2"]},
            {"filter": "name='fs1'", "context_names": ["array2"]},
        ]

    @CALLERS
    def test_refused_read_without_a_message_fails_the_task(self, caller):
        """An error without a message is reported as an unknown error."""
        client = Client(ErrorResponse(403, [ApiError(None, None)]))
        assert failure(run(caller, client, state="absent")) == (
            "Failed to read filesystem fs1. Error: Unknown error"
        )
