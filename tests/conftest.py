# Copyright: (c) 2026, Pure Storage Ansible Team <pure-ansible-team@everpuredata.com>
# GNU General Public License v3.0+ (see COPYING.GPLv3 or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Shared pytest fixtures for FlashBlade Collection tests."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import importlib
import os
import sys
import types

import pytest
from unittest.mock import Mock, MagicMock

COLLECTION = "ansible_collections.everpure.flashblade"
# The functions of plugins/module_utils/common.py that say whether a value is
# the name of one object. A module under test always runs with the functions
# themselves, see real_name_helpers().
NAME_HELPERS = (
    "absent_unless_one_object_name",
    "drop_unless_one_object_name",
    "one_object_name",
    "removed_object_name",
    "same_object_name",
    "use_removed_object_name",
)
# The function of the same file that reads the name of the array, which a
# module takes as the context of a task without one on a member of a fleet.
# A module under test runs with it as well.
ARRAY_NAME_HELPERS = ("local_array_name",)
# The function of the same file that reads the realm a removing task names,
# to tell an object that is missing from one the identity of the task is not
# shown. A module under test runs with it as well.
REALM_HELPERS = ("fail_if_realm_is_not_shown",)
REAL_HELPERS = NAME_HELPERS + ARRAY_NAME_HELPERS + REALM_HELPERS


@pytest.hookimpl(trylast=True)
def pytest_configure(config):
    """Make the checkout importable under its collection name.

    plugins/module_utils imports its own files by that name. It is registered
    here where nothing else provides it; trylast lets a plugin that does
    provide it, such as pytest-ansible, go first.
    """
    try:
        importlib.import_module(COLLECTION)
        return
    except ImportError:
        pass
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    parts = COLLECTION.split(".")
    for depth in range(1, len(parts) + 1):
        name = ".".join(parts[:depth])
        if name in sys.modules:
            continue
        module = types.ModuleType(name)
        module.__path__ = [root] if depth == len(parts) else []
        sys.modules[name] = module
        if depth > 1:
            setattr(sys.modules[".".join(parts[: depth - 1])], parts[depth - 1], module)


def pytest_sessionstart(session):
    """Import plugins/module_utils/common.py before any test file is imported.

    The test files of the modules replace the module_utils of the collection
    with stand-ins. Imported after one of them, common.py is built with a
    stand-in for LooseVersion and cannot compare REST versions: its
    get_rest_api_version() then fails in the tests of common.py. That is the
    case when those tests run after the test file of a module. Of the
    functions that the modules under test get from common.py, see
    real_name_helpers(), the read of a realm compares REST versions as well.
    Imported here, common.py is the same in every run.
    """
    importlib.import_module("plugins.module_utils.common")


@pytest.fixture(autouse=True)
def real_name_helpers():
    """Give every module under test the name helpers themselves.

    The test files replace module_utils with stand-ins before they import a
    module, so a helper the module imports from there is a stand-in: called,
    it returns another stand-in and never ends a task, and a test of a
    removing task would pass without the name being checked at all. The
    name helpers need no client and no array, so before each test every
    imported module of plugins/modules gets the functions of
    plugins/module_utils/common.py under the names it imports. That holds
    for every test file, whatever stand-in it uses, whichever file imported
    the module first and after a module was reloaded. A test that wants a
    stand-in for a name helper patches it itself.

    The same is done for the read of the name of the array. A module asks
    for it only for a task without a context on a member of a fleet: a test
    of such a task gives its client the answer of the array, with its
    status code.

    And for the read of the realm that a removing task names. A module asks
    for it only after the array answered "does not exist" for an object
    named realm::name: a test of such a task gives its client the answer of
    the array to the read of that realm.
    """
    modules = [
        module
        for name, module in list(sys.modules.items())
        if name.startswith("plugins.modules.")
        and isinstance(module, types.ModuleType)
        and [helper for helper in REAL_HELPERS if helper in vars(module)]
    ]
    if not modules:
        return
    common = importlib.import_module("plugins.module_utils.common")
    for module in modules:
        for helper in REAL_HELPERS:
            if helper in vars(module):
                setattr(module, helper, getattr(common, helper))


@pytest.fixture
def mock_module():
    """Create a mock Ansible module with common parameters.

    Returns:
        Mock: Mock AnsibleModule instance with default parameters
    """
    module = Mock()
    module.params = {
        "fb_url": "flashblade.example.com",
        "api_token": "T-test-token-12345",
        "disable_warnings": True,
        "state": "present",
    }
    module.check_mode = False
    module.fail_json = Mock(side_effect=Exception("fail_json called"))
    module.exit_json = Mock(side_effect=Exception("exit_json called"))
    return module


@pytest.fixture
def mock_blade():
    """Create a mock FlashBlade client.

    Returns:
        Mock: Mock FlashBlade client with common API methods
    """
    blade = MagicMock()

    # Mock API version
    blade.get_versions.return_value.items = ["2.10"]

    # Mock successful responses by default
    mock_response = Mock()
    mock_response.status_code = 200
    mock_response.errors = []

    # Set default return values for common API calls
    blade.get_file_systems.return_value = mock_response
    blade.post_file_systems.return_value = mock_response
    blade.patch_file_systems.return_value = mock_response
    blade.delete_file_systems.return_value = mock_response

    blade.get_buckets.return_value = mock_response
    blade.post_buckets.return_value = mock_response
    blade.patch_buckets.return_value = mock_response
    blade.delete_buckets.return_value = mock_response

    return blade


@pytest.fixture
def mock_error_response():
    """Create a mock error response from FlashBlade API.

    Returns:
        Mock: Mock response with error
    """
    response = Mock()
    response.status_code = 400
    error = Mock()
    error.message = "Test error message"
    response.errors = [error]
    return response


@pytest.fixture
def mock_empty_error_response():
    """Create a mock error response with empty errors list.

    Returns:
        Mock: Mock response with empty errors
    """
    response = Mock()
    response.status_code = 400
    response.errors = []
    return response


@pytest.fixture
def mock_filesystem():
    """Create a mock filesystem object.

    Returns:
        Mock: Mock filesystem with common attributes
    """
    fs = Mock()
    fs.name = "test-fs"
    fs.provisioned = 107374182400  # 100GB in bytes
    fs.destroyed = False
    fs.nfs = Mock()
    fs.nfs.v3_enabled = True
    fs.nfs.v4_1_enabled = True
    fs.smb = Mock()
    fs.smb.enabled = False
    fs.http = Mock()
    fs.http.enabled = False
    fs.snapshot_directory_enabled = False
    return fs


@pytest.fixture
def mock_bucket():
    """Create a mock S3 bucket object.

    Returns:
        Mock: Mock bucket with common attributes
    """
    bucket = Mock()
    bucket.name = "test-bucket"
    bucket.account = Mock()
    bucket.account.name = "test-account"
    bucket.destroyed = False
    bucket.versioning = "none"
    bucket.object_lock_config = Mock()
    bucket.object_lock_config.enabled = False
    return bucket


@pytest.fixture
def mock_api_exception():
    """Create a mock API exception.

    Returns:
        Exception: Mock exception for API errors
    """
    exception = Exception("API call failed")
    exception.status = 400
    exception.reason = "Bad Request"
    return exception
