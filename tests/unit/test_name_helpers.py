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
# The read of the name of the array, the context of a task that gives none,
# reaches the modules in the same way.
ARRAY_NAME_HELPER = "local_array_name"
# So does the read of the realm that a removing task names.
REALM_HELPER = "fail_if_realm_is_not_shown"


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
    for helper in _name_helpers() + [ARRAY_NAME_HELPER, REALM_HELPER]:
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
            "removed_object_name",
            "same_object_name",
            "use_removed_object_name",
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

    @pytest.mark.parametrize("given", ["fs1,", ",fs1", "fs1,,", " fs1 , "])
    def test_module_under_test_takes_a_stray_comma_for_the_name(self, probe, given):
        """A stand-in would leave the value as it is and end nothing."""
        task = MagicMock()
        task.params = {"state": "absent", "name": given, "account": given}
        task.exit_json.side_effect = SystemExit
        probe.absent_unless_one_object_name(task, ["name"])
        probe.use_removed_object_name(task, ["account"])
        assert task.params == {"state": "absent", "name": "fs1", "account": "fs1"}
        assert probe.removed_object_name(given) == "fs1"
        task.warn.assert_not_called()
        task.exit_json.assert_not_called()

    @pytest.mark.parametrize("given", ["fs1,", ",fs1", "fs1,,", " fs1 , "])
    def test_module_under_test_leaves_a_task_that_does_not_remove(self, probe, given):
        task = MagicMock()
        task.params = {"state": "present", "name": given, "account": given}
        probe.absent_unless_one_object_name(task, ["name"])
        probe.use_removed_object_name(task, ["account"])
        assert task.params == {"state": "present", "name": given, "account": given}
        task.warn.assert_not_called()
        task.exit_json.assert_not_called()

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

    def test_module_gets_the_read_of_the_realm_itself(self, probe):
        assert inspect.isfunction(getattr(_common(), REALM_HELPER))
        assert getattr(probe, REALM_HELPER) is getattr(_common(), REALM_HELPER)

    def test_read_of_the_realm_put_back_is_replaced_before_the_next_test(self, probe):
        assert getattr(probe, REALM_HELPER) is getattr(_common(), REALM_HELPER)
        setattr(probe, REALM_HELPER, MagicMock(name=REALM_HELPER))

    def test_read_of_the_realm_was_replaced_again(self, probe):
        assert getattr(probe, REALM_HELPER) is getattr(_common(), REALM_HELPER)

    def test_module_under_test_fails_for_a_realm_that_is_not_shown(self, probe):
        """The read does its work: a stand-in would fail nothing."""
        task = MagicMock()
        task.fail_json.side_effect = SystemExit
        client = MagicMock()
        client.get_realms.return_value = types.SimpleNamespace(
            status_code=200, items=[]
        )
        with pytest.raises(SystemExit):
            getattr(probe, REALM_HELPER)(
                task, client, "realm1", "Bucket realm1::bucket1", "2.30"
            )
        task.fail_json.assert_called_once_with(
            msg="Bucket realm1::bucket1 cannot be looked up: realm realm1 is not "
            "shown to the identity of this task."
        )
        client.get_realms.assert_called_once_with(names=["realm1"])

    def test_module_under_test_compares_the_rest_version_for_the_realm(self, probe):
        """Also in a run that starts with the test file of a module: an array
        without realms is not asked for one."""
        task = MagicMock()
        client = MagicMock()
        read = getattr(probe, REALM_HELPER)
        assert read(task, client, "realm1", "Bucket realm1::bucket1", "2.18") is False
        assert client.mock_calls == []
        task.fail_json.assert_not_called()

    def test_common_compares_versions_with_the_version_class(self):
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
            for helper in _name_helpers() + [ARRAY_NAME_HELPER, REALM_HELPER]:
                if helper in vars(module):
                    assert vars(module)[helper] is getattr(common, helper), name
