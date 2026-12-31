# Copyright: (c) 2026, Everpure Ansible Team <pure-ansible-team@everpuredata.com>
# GNU General Public License v3.0+ (see COPYING.GPLv3 or https://www.gnu.org/licenses/gpl-3.0.txt)

"""The name helpers of module_utils reach every module under test.

The test files of the modules replace module_utils with stand-ins, so a
helper a module imports from there would be a stand-in that checks nothing.
tests/conftest.py gives each module the name helpers themselves before every
test. These tests hold a stand-in module to that, so that no test file has
to do anything for it.
"""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import importlib
import inspect
import sys
import types
from unittest.mock import MagicMock

import pytest

PROBE = "plugins.modules.purefb_name_helper_probe"
# The check of a context on an array without fleets reaches the modules in
# the same way.
CONTEXT_HELPER = "fail_if_context_without_fleet"
# So does the read of the name of the array, the context of a task that
# gives none.
ARRAY_NAME_HELPER = "local_array_name"


def _common():
    """plugins/module_utils/common.py itself, which no test file replaces."""
    return importlib.import_module("plugins.module_utils.common")


def _name_helpers():
    """The public functions of common.py that deal with the name of one object."""
    return sorted(
        name
        for name, function in vars(_common()).items()
        if inspect.isfunction(function)
        and name.endswith("_object_name")
        and not name.startswith("_")
    )


@pytest.fixture(scope="module", autouse=True)
def probe():
    """A module of plugins/modules whose imports from module_utils are stand-ins."""
    module = types.ModuleType(PROBE)
    for helper in _name_helpers() + [CONTEXT_HELPER, ARRAY_NAME_HELPER]:
        setattr(module, helper, MagicMock(name=helper))
    module.get_error_message = MagicMock(name="get_error_message")
    sys.modules[PROBE] = module
    yield module
    del sys.modules[PROBE]


class TestNameHelpersReachTheModules:
    """What tests/conftest.py does before each test."""

    def test_there_are_name_helpers(self):
        assert _name_helpers() == [
            "absent_unless_one_object_name",
            "drop_unless_one_object_name",
            "one_object_name",
            "same_object_name",
        ]

    def test_module_gets_every_name_helper_itself(self, probe):
        """Also a helper added later: none is left a stand-in."""
        for helper in _name_helpers():
            assert getattr(probe, helper) is getattr(_common(), helper), helper

    def test_stand_in_put_back_is_replaced_before_the_next_test(self, probe):
        """As after a reload of the module, which imports the stand-ins again."""
        assert probe.one_object_name is _common().one_object_name
        probe.one_object_name = MagicMock(name="one_object_name")

    def test_stand_in_was_replaced_again(self, probe):
        assert probe.one_object_name is _common().one_object_name

    def test_nothing_else_of_the_module_is_touched(self, probe):
        """Every other import from module_utils stays the stand-in it was."""
        assert isinstance(probe.get_error_message, MagicMock)
        module = types.ModuleType(PROBE + "_bare")
        assert not [helper for helper in _name_helpers() if hasattr(module, helper)]

    def test_module_under_test_ends_a_removing_task_for_a_pattern(self, probe):
        """The helper does its work: a stand-in would end nothing."""
        task = MagicMock()
        task.params = {"state": "absent", "name": "fs*"}
        task.exit_json.side_effect = SystemExit
        with pytest.raises(SystemExit):
            probe.absent_unless_one_object_name(task, ["name"])
        task.warn.assert_called_once()
        task.exit_json.assert_called_once_with(changed=False)

    def test_module_gets_the_context_check_itself(self, probe):
        assert inspect.isfunction(getattr(_common(), CONTEXT_HELPER))
        assert getattr(probe, CONTEXT_HELPER) is getattr(_common(), CONTEXT_HELPER)

    def test_context_check_put_back_is_replaced_before_the_next_test(self, probe):
        assert getattr(probe, CONTEXT_HELPER) is getattr(_common(), CONTEXT_HELPER)
        setattr(probe, CONTEXT_HELPER, MagicMock(name=CONTEXT_HELPER))

    def test_context_check_was_replaced_again(self, probe):
        assert getattr(probe, CONTEXT_HELPER) is getattr(_common(), CONTEXT_HELPER)

    def test_module_under_test_fails_a_context_on_an_array_without_fleets(self, probe):
        """The check does its work: a stand-in would fail nothing."""
        task = MagicMock()
        task.params = {"state": "present", "context": "array2"}
        task.fail_json.side_effect = SystemExit
        client = MagicMock()
        client.get_arrays.return_value = types.SimpleNamespace(
            status_code=200, items=[types.SimpleNamespace(name="array1")]
        )
        with pytest.raises(SystemExit):
            getattr(probe, CONTEXT_HELPER)(task, client, "2.16")
        task.fail_json.assert_called_once()
        assert task.fail_json.call_args.kwargs["msg"].startswith(
            "Array array2 named in context is not in the fleet. Error: "
        )
        client.get_arrays.assert_called_once_with()

    def test_module_gets_the_read_of_the_array_name_itself(self, probe):
        assert inspect.isfunction(getattr(_common(), ARRAY_NAME_HELPER))
        assert getattr(probe, ARRAY_NAME_HELPER) is getattr(
            _common(), ARRAY_NAME_HELPER
        )

    def test_read_of_the_array_name_put_back_is_replaced_before_the_next_test(
        self, probe
    ):
        assert getattr(probe, ARRAY_NAME_HELPER) is getattr(
            _common(), ARRAY_NAME_HELPER
        )
        setattr(probe, ARRAY_NAME_HELPER, MagicMock(name=ARRAY_NAME_HELPER))

    def test_read_of_the_array_name_was_replaced_again(self, probe):
        assert getattr(probe, ARRAY_NAME_HELPER) is getattr(
            _common(), ARRAY_NAME_HELPER
        )

    def test_module_under_test_reads_the_name_of_the_array(self, probe):
        """The read does its work: a stand-in would return another stand-in."""
        task = MagicMock()
        client = MagicMock()
        client.get_arrays.return_value = types.SimpleNamespace(
            status_code=200, items=[types.SimpleNamespace(name="array1")]
        )
        assert getattr(probe, ARRAY_NAME_HELPER)(task, client) == "array1"
        task.fail_json.assert_not_called()
        client.get_arrays.assert_called_once_with()

    def test_module_under_test_fails_a_refused_read_of_the_array_name(self, probe):
        """A stand-in would fail nothing."""
        task = MagicMock()
        task.fail_json.side_effect = SystemExit
        client = MagicMock()
        client.get_arrays.return_value = types.SimpleNamespace(
            status_code=403,
            errors=[types.SimpleNamespace(message="Operation not permitted.")],
        )
        with pytest.raises(SystemExit):
            getattr(probe, ARRAY_NAME_HELPER)(task, client)
        task.fail_json.assert_called_once_with(
            msg="Failed to get the name of the array. Error: Operation not permitted."
        )

    def test_context_check_compares_versions_with_the_version_class(self):
        """Also in a run that starts with the test file of a module, which
        replaces the module_utils of the collection with stand-ins."""
        version = _common().LooseVersion
        assert inspect.isclass(version)
        assert version("2.9") < version("2.17") < version("2.100")

    def test_every_imported_module_has_the_name_helpers_themselves(self):
        """Every module of plugins/modules that the test files of this run imported."""
        common = _common()
        for name, module in sorted(sys.modules.items()):
            if not name.startswith("plugins.modules."):
                continue
            if not isinstance(module, types.ModuleType):
                continue
            for helper in _name_helpers() + [CONTEXT_HELPER, ARRAY_NAME_HELPER]:
                if helper in vars(module):
                    assert vars(module)[helper] is getattr(common, helper), name
