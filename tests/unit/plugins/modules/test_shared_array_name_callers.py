# Copyright: (c) 2026, Everpure Ansible Team <pure-ansible-team@everpuredata.com>
# GNU General Public License v3.0+ (see COPYING.GPLv3 or https://www.gnu.org/licenses/gpl-3.0.txt)

"""The context of a task that gives none, in every module that sets it.

On an array that is a member of a fleet a task without a context is sent
with the name of the array as its context. The modules read that name with
local_array_name() of module_utils. Here main() of each of them runs with
the shared helpers as they are, up to the first request that follows the
read; only the SDK client is a stand-in, which answers as the array does.
"""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import inspect
import sys
from contextlib import ExitStack
from unittest.mock import MagicMock, Mock, patch

import pytest

from plugins.module_utils import common as shared_common
from plugins.module_utils import purefb as shared_purefb
from plugins.module_utils import time_utils as shared_time_utils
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
# The time helpers themselves, as the test file of purefb_lifecycle binds
# them: a module that is imported here first is the one its own test file
# gets.
sys.modules[
    "ansible_collections.everpure.flashblade.plugins.module_utils.time_utils"
] = shared_time_utils

from plugins.modules import (
    purefb_bucket,
    purefb_bucket_access,
    purefb_bucket_lifecycle,
    purefb_bucket_replica,
    purefb_export,
    purefb_fs,
    purefb_groupquota,
    purefb_lifecycle,
    purefb_local_ds,
    purefb_local_group,
    purefb_local_user,
    purefb_object_role,
    purefb_quota_policy,
    purefb_remote_cred,
    purefb_s3_export_policy,
    purefb_s3acc,
    purefb_s3acc_export,
    purefb_s3user,
    purefb_snap,
    purefb_userpolicy,
    purefb_userquota,
)

MODULES = {
    "purefb_bucket": purefb_bucket,
    "purefb_bucket_access": purefb_bucket_access,
    "purefb_bucket_lifecycle": purefb_bucket_lifecycle,
    "purefb_bucket_replica": purefb_bucket_replica,
    "purefb_export": purefb_export,
    "purefb_fs": purefb_fs,
    "purefb_groupquota": purefb_groupquota,
    "purefb_lifecycle": purefb_lifecycle,
    "purefb_local_ds": purefb_local_ds,
    "purefb_local_group": purefb_local_group,
    "purefb_local_user": purefb_local_user,
    "purefb_object_role": purefb_object_role,
    "purefb_quota_policy": purefb_quota_policy,
    "purefb_remote_cred": purefb_remote_cred,
    "purefb_s3_export_policy": purefb_s3_export_policy,
    "purefb_s3acc": purefb_s3acc,
    "purefb_s3acc_export": purefb_s3acc_export,
    "purefb_s3user": purefb_s3user,
    "purefb_snap": purefb_snap,
    "purefb_userpolicy": purefb_userpolicy,
    "purefb_userquota": purefb_userquota,
}
# A task of each module, and what each of its other states adds to it
TASKS = {
    "purefb_bucket": {"name": "bkt1", "account": "account1"},
    "purefb_bucket_access": {"name": "bkt1", "rule": "rule1"},
    "purefb_bucket_lifecycle": {
        "bucket": "bkt1",
        "name": "rule1",
        "keep_previous_for": "2d",
    },
    "purefb_bucket_replica": {
        "name": "bkt1",
        "target": "array2",
        "target_bucket": "bkt1",
        "credential": "array2/cred1",
    },
    "purefb_export": {"name": "export1", "filesystem": "fs1"},
    "purefb_fs": {"name": "fs1", "size": "1G"},
    "purefb_groupquota": {"name": "fs1", "gid": 5001, "quota": "1G"},
    "purefb_lifecycle": {"bucket": "bkt1", "name": "rule1", "keep_previous_for": "2d"},
    "purefb_local_ds": {"name": "lds1"},
    "purefb_local_group": {"name": "group1", "local_directory_service": "lds1"},
    "purefb_local_user": {
        "name": "user1",
        "local_directory_service": "lds1",
        "primary_group": "group1",
    },
    "purefb_object_role": {"name": "role1", "account": "account1"},
    "purefb_quota_policy": {"name": "policy1"},
    "purefb_remote_cred": {
        "name": "cred1",
        "target": "array2",
        "access_key": "PSFBIKZFCAAAAAAA",
        "secret": "0123456789abcdef",
    },
    "purefb_s3_export_policy": {"name": "policy1"},
    "purefb_s3acc": {"name": "account1"},
    "purefb_s3acc_export": {
        "account": "account1",
        "server": "server1",
        "policy": "policy1",
    },
    "purefb_s3user": {"name": "user1", "account": "account1"},
    "purefb_snap": {"name": "fs1", "suffix": "snap1"},
    "purefb_userpolicy": {"name": "user1", "account": "account1", "policy": ["pol1"]},
    "purefb_userquota": {"name": "fs1", "uid": 5001, "quota": "1G"},
}
OTHER_STATES = {
    "purefb_s3user": {
        "remove_key": {"key_name": "PSFBIKZFCAAAAAAA"},
        "keystate": {"key_name": "PSFBIKZFCAAAAAAA", "enable_key": False},
    },
    "purefb_snap": {"restore": {}, "copy": {"target_fs": "fs2"}},
    "purefb_userpolicy": {"show": {}},
}
# Every module in every state it has
CASES = [
    (name, state)
    for name in sorted(MODULES)
    for state in ["present", "absent"] + sorted(OTHER_STATES.get(name, {}))
]
EVERY_MODULE = pytest.mark.parametrize("name", sorted(MODULES))
EVERY_STATE = pytest.mark.parametrize(
    "name,state", CASES, ids=["{0}-{1}".format(*case) for case in CASES]
)
CHECK_MODE = pytest.mark.parametrize("check_mode", [False, True])
# Above the REST version from which each of the modules sends a context
REST_VERSION = "2.31"
FAILED = "Failed to get the name of the array. Error: {0}"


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
        self.items = items
        self.total_item_count = len(items)
        self.headers = None


class Item:
    """An object as the SDK models it: a field the array left out is None."""

    def __init__(self, name=None):
        self.name = name


class UnnamedItem:
    """An object as a model lists it that raises for a field the array left
    out: it has no name at all."""


def refused(status_code, message):
    """The answer of the array to a request it refuses."""
    return ErrorResponse(status_code, [ApiError(None, message)])


# Answers to the read of the arrays that hold no array, with the reason
NO_ARRAY = {
    "refused": (
        lambda: refused(403, "Operation not permitted."),
        "Operation not permitted.",
    ),
    "server_error": (lambda: refused(500, "Internal error."), "Internal error."),
    "no_message": (lambda: refused(403, None), "Unknown error"),
    "empty": (lambda: ValidResponse([]), "the array returned no array."),
}
# Answers that hold an array without a name, with what stands for the name
UNNAMED = {
    "name_none": (lambda: ValidResponse([Item()]), None),
    "name_blank": (lambda: ValidResponse([Item("")]), ""),
    "no_name_field": (lambda: ValidResponse([UnnamedItem()]), None),
}
NO_NAME = dict(NO_ARRAY, **UNNAMED)
EVERY_ANSWER_WITHOUT_AN_ARRAY = pytest.mark.parametrize("answer", sorted(NO_ARRAY))
EVERY_ARRAY_WITHOUT_A_NAME = pytest.mark.parametrize("answer", sorted(UNNAMED))
EVERY_ANSWER_WITHOUT_A_NAME = pytest.mark.parametrize("answer", sorted(NO_NAME))


class FirstRequestOfTheTask(Exception):
    """The request that follows the reads that settle the context."""


class Client:
    """Stands in for the SDK client of the array array1.

    It answers the reads of the fleets and of the arrays, records them and
    ends the task at any other request: what a module does with its context
    is left to the tests of that module. The REST versions are answered as
    well, for a shared helper that reads them, and are not recorded.
    """

    def __init__(self, arrays=None, fleets=None):
        self.requests = []
        self.version = REST_VERSION
        self._arrays = arrays or ValidResponse([Item("array1")])
        self._fleets = fleets or ValidResponse([Item("fleet1")])

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)

        def request(*args, **kwargs):
            assert not args, (name, args)
            if name == "get_versions":
                minor = int(self.version.split(".")[1])
                return ValidResponse(["2.{0}".format(n) for n in range(minor + 1)])
            self.requests.append((name, kwargs))
            if name == "get_fleets":
                return self._fleets
            if name == "get_arrays":
                return self._arrays
            raise FirstRequestOfTheTask(name)

        return request

    def names(self):
        return [name for name, kwargs in self.requests]


def run(name, client, state="present", check_mode=False, version=REST_VERSION, **task):
    """Run main() of a module for a task; returns the module of the task."""
    module_under_test = MODULES[name]
    client.version = version
    params = dict(TASKS[name], fb_url="array1.example.com", api_token="T-token")
    params.update(OTHER_STATES.get(name, {}).get(state, {}))
    params.update(task, state=state)
    made = []

    def ansible_module(argument_spec, **kwargs):
        module = Mock()
        module.params = {}
        for option, spec in argument_spec.items():
            default = spec.get("default")
            if spec.get("type") == "bool" and isinstance(default, str):
                default = default.lower() == "true"
            module.params[option] = default
        assert set(params) <= set(module.params), set(params) - set(module.params)
        module.params.update(params)
        module.check_mode = check_mode
        module.fail_json.side_effect = SystemExit("fail_json called")
        module.exit_json.side_effect = SystemExit("exit_json called")
        made.append(module)
        return module

    with ExitStack() as stack:
        # every helper of module_utils the module imports, as it is
        for shared in (shared_common, shared_time_utils):
            for helper, real in vars(shared).items():
                if not (inspect.isfunction(real) or inspect.isclass(real)):
                    continue
                if getattr(real, "__module__", None) != shared.__name__:
                    continue
                if helper in vars(module_under_test):
                    stack.enter_context(patch.object(module_under_test, helper, real))
        for helper, real in (
            ("AnsibleModule", Mock(side_effect=ansible_module)),
            ("purefb_argument_spec", shared_purefb.purefb_argument_spec),
            ("get_system", Mock(return_value=client)),
            ("get_rest_api_version", Mock(return_value=version)),
            ("LooseVersion", RealLooseVersion),
        ):
            stack.enter_context(patch.object(module_under_test, helper, real))
        if hasattr(module_under_test, "HAS_PYPURECLIENT"):
            stack.enter_context(
                patch.object(module_under_test, "HAS_PYPURECLIENT", True)
            )
        stack.enter_context(
            patch.object(shared_common, "LooseVersion", RealLooseVersion)
        )
        try:
            module_under_test.main()
        except (SystemExit, FirstRequestOfTheTask):
            pass
    return made[0]


class TestNameOfTheArrayIsReadWithTheSharedHelper:
    """Each module asks local_array_name() for the name of the array."""

    @EVERY_MODULE
    def test_module_runs_with_the_helper_of_the_collection(self, name):
        real_common = sys.modules["plugins.module_utils.common"]
        assert MODULES[name].local_array_name is real_common.local_array_name

    @EVERY_MODULE
    def test_module_has_no_read_of_its_own(self, name):
        source = inspect.getsource(MODULES[name])
        assert "get_arrays().items" not in source
        assert "def _local_array_name" not in source


class TestFleetMemberWithoutAContext:
    """A task without a context on an array that is a member of a fleet."""

    @CHECK_MODE
    @EVERY_STATE
    def test_name_of_the_array_becomes_the_context(self, name, state, check_mode):
        """The fleets and the arrays are read, each once and without
        arguments, and the task goes on with the name of the array."""
        client = Client()
        module = run(name, client, state=state, check_mode=check_mode)
        module.fail_json.assert_not_called()
        assert module.params["context"] == "array1"
        assert client.requests[:2] == [("get_fleets", {}), ("get_arrays", {})]
        assert client.names().count("get_arrays") == 1
        for request, kwargs in client.requests[2:]:
            assert kwargs.get("context_names", ["array1"]) == ["array1"], request

    @CHECK_MODE
    @EVERY_ANSWER_WITHOUT_AN_ARRAY
    @EVERY_STATE
    def test_read_without_an_array_fails_the_task(
        self, name, state, answer, check_mode
    ):
        """No traceback: the task fails with the reason and nothing is sent
        after the read, in check mode and in a real run."""
        arrays, reason = NO_ARRAY[answer]
        client = Client(arrays=arrays())
        module = run(name, client, state=state, check_mode=check_mode)
        module.fail_json.assert_called_once_with(msg=FAILED.format(reason))
        module.exit_json.assert_not_called()
        assert client.requests == [("get_fleets", {}), ("get_arrays", {})]

    @CHECK_MODE
    @EVERY_ARRAY_WITHOUT_A_NAME
    @EVERY_STATE
    def test_array_without_a_name_leaves_the_task_without_a_context(
        self, name, state, answer, check_mode
    ):
        """The task goes on as it does on an array that is in no fleet: its
        requests carry no context and go to the array that receives them.
        A record without the field does not end in a traceback."""
        arrays, given = UNNAMED[answer]
        client = Client(arrays=arrays())
        module = run(name, client, state=state, check_mode=check_mode)
        module.fail_json.assert_not_called()
        assert module.params["context"] == given and not module.params["context"]
        assert client.requests[:2] == [("get_fleets", {}), ("get_arrays", {})]
        assert client.names().count("get_arrays") == 1
        for request, kwargs in client.requests[2:]:
            assert "context_names" not in kwargs, request


class TestNameOfTheArrayIsNotRead:
    """The tasks that need no name: the read is not made for them."""

    @CHECK_MODE
    @EVERY_ANSWER_WITHOUT_A_NAME
    @EVERY_STATE
    def test_array_that_is_in_no_fleet(self, name, state, answer, check_mode):
        """The task has no context then, whatever the read would answer."""
        client = Client(arrays=NO_NAME[answer][0](), fleets=ValidResponse([]))
        module = run(name, client, state=state, check_mode=check_mode)
        module.fail_json.assert_not_called()
        assert module.params["context"] == ""
        assert client.requests[0] == ("get_fleets", {})
        assert "get_arrays" not in client.names()

    @EVERY_STATE
    def test_fleets_that_cannot_be_read(self, name, state):
        """As for an array that is in no fleet."""
        client = Client(
            arrays=NO_NAME["refused"][0](),
            fleets=refused(403, "Operation not permitted."),
        )
        module = run(name, client, state=state)
        module.fail_json.assert_not_called()
        assert module.params["context"] == ""
        assert "get_arrays" not in client.names()

    @pytest.mark.parametrize("context", ["array1", "array2"])
    @EVERY_STATE
    def test_task_with_a_context(self, name, state, context):
        """The context of the task is kept; neither the fleets nor the
        arrays are read."""
        client = Client(arrays=NO_NAME["refused"][0]())
        module = run(name, client, state=state, context=context)
        module.fail_json.assert_not_called()
        assert module.params["context"] == context
        assert "get_fleets" not in client.names()
        assert "get_arrays" not in client.names()

    @EVERY_STATE
    def test_array_before_the_version_of_fleets(self, name, state):
        """No module sets a context on an array that has no fleets."""
        client = Client(arrays=NO_NAME["refused"][0]())
        module = run(name, client, state=state, version="2.16")
        assert module.params["context"] == ""
        assert "get_fleets" not in client.names()
        assert "get_arrays" not in client.names()
