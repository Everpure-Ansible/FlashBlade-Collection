# Copyright: (c) 2026, Everpure Ansible Team <pure-ansible-team@everpuredata.com>
# GNU General Public License v3.0+ (see COPYING.GPLv3 or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Unit tests for purefb_snmp_mgr module."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import sys
import multiprocessing
import ctypes
from contextlib import ExitStack
from types import SimpleNamespace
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

from plugins.modules.purefb_snmp_mgr import main, _readable

MOD = "plugins.modules.purefb_snmp_mgr"
REFUSED = "Operation not permitted."
MASKED = "****"
LIST_FAILED = "Failed to list SNMP managers. Error: {0}"
TEST_FAILED = "Failed to test SNMP manager {0}. Error: {1}"
GET_FAILED = "Failed to get configuration for SNMP manager {0}. Error: {1}"
NOT_CONFIGURED = "SNMP Manager {0} not configured"
NOT_TESTED = "SNMP manager {0} was not tested: check mode sends no test trap."
CREATE_FAILED = "Failed to create {0} SNMP manager manager1. Error: {1}"
UPDATE_FAILED = "Failed to update {0} SNMP manager manager1. Error: {1}"
DELETE_FAILED = "Delete SNMP manager manager1 failed. Error: {0}"
AUTH_LENGTH = "auth_password must be between 8 and 32 characters"
PRIVACY_LENGTH = "privacy_password must be between 8 and 63 characters"
STATES = ["present", "absent", "test"]
# Names that are not the manager "manager1": another name and a realm-style
# name (SNMP managers have no realm form).
OTHER_NAMES = ["manager2", "realm1::manager1"]
EXISTS = "Manager {0} already exists."
STORED_AS = "SNMP manager {0} is stored as {1}. Use the stored spelling of the name."
# (name the array holds, name of the task): they differ only in letter case.
OTHER_SPELLINGS = [("manager1", "MANAGER1"), ("Manager1", "manager1")]
# the states that create, change or test a manager
NOT_REMOVING = ["present", "test"]
NOT_REMOVED = (
    "SNMP manager {0} does not exist. The array holds {1}, which was not "
    "removed: use the stored spelling of the name to remove it."
)
# the warnings of the name check of the collection for a removing task
LIST_OR_PATTERN = (
    "name {0!r} is not the name of one object: the array reads a comma as a "
    "separator of names and * as a pattern. Nothing was removed."
)
EMPTY_NAME = (
    "name {0!r} is not the name of one object: it is empty. Nothing was removed."
)


class ExitJson(Exception):
    """Raised by the exit_json stand-in: the real one ends the module."""


class FailJson(Exception):
    """Raised by the fail_json stand-in: the real one ends the module."""


def _module(check_mode=False, **params):
    module = Mock()
    module.params = {
        "name": "manager1",
        "state": "present",
        "host": None,
        "user": None,
        "notification": "trap",
        "auth_passphrase": None,
        "auth_protocol": None,
        "privacy_passphrase": None,
        "privacy_protocol": None,
        "version": None,
        "community": None,
    }
    module.params.update(params)
    module.check_mode = check_mode
    module.exit_json = Mock(side_effect=ExitJson)
    module.fail_json = Mock(side_effect=FailJson)
    return module


def _v2c_manager(name="manager1", host="192.0.2.10", notification="trap"):
    """A v2c manager as the array returns it.

    The community string comes back masked and the v3 block is empty.
    """
    return SimpleNamespace(
        id="10000000-0000-4000-8000-000000000001",
        name=name,
        host=host,
        notification=notification,
        v2c=SimpleNamespace(community=MASKED),
        v3=SimpleNamespace(),
        version="v2c",
    )


def _v3_manager(name="manager1", host="192.0.2.12", notification="trap"):
    """A v3 manager as the array returns it.

    The passphrases come back masked and the v2c block is empty.
    """
    return SimpleNamespace(
        id="10000000-0000-4000-8000-000000000003",
        name=name,
        host=host,
        notification=notification,
        v2c=SimpleNamespace(),
        v3=SimpleNamespace(
            auth_passphrase=MASKED,
            auth_protocol="SHA",
            privacy_passphrase=MASKED,
            privacy_protocol="AES",
            user="snmpuser",
        ),
        version="v3",
    )


def _component(name="manager1", **fields):
    """The result of a manager test: a test trap sent by a fabric module."""
    component = SimpleNamespace(
        component_address="192.0.2.1",
        component_name="FM1",
        description="Send a test trap to a manager",
        destination="192.0.2.10",
        enabled=True,
        resource=SimpleNamespace(name=name),
        result_details=(
            "Test trap sent to '{0}'. Check the remote machine to ensure it "
            "was correctly delivered.".format(name)
        ),
        success=True,
        test_type="message-sending",
    )
    for field, value in fields.items():
        setattr(component, field, value)
    return component


def _reported(name="manager1", **fields):
    """What the module returns for one test result."""
    reported = {
        "component_address": "192.0.2.1",
        "component_name": "FM1",
        "description": "Send a test trap to a manager",
        "destination": "192.0.2.10",
        "enabled": "true",
        "result_details": (
            "Test trap sent to '{0}'. Check the remote machine to ensure it "
            "was correctly delivered.".format(name)
        ),
        "success": "true",
        "test_type": "message-sending",
        "resource_name": name,
    }
    reported.update(fields)
    return reported


def _valid(items):
    """A response to a request the array accepted."""
    res = Mock(spec=["status_code", "items", "total_item_count", "headers"])
    res.status_code = 200
    res.items = list(items)
    res.total_item_count = len(res.items)
    res.headers = {}
    return res


def _error(message=REFUSED, status_code=400):
    """A response to a request the array refused: it carries no items."""
    res = Mock(spec=["status_code", "errors", "headers"])
    res.status_code = status_code
    res.errors = []
    if message is not None:
        res.errors = [
            SimpleNamespace(context=None, location_context=None, message=message)
        ]
    res.headers = {}
    return res


def _error_message(response, default="Unknown error"):
    """What get_error_message of module_utils returns for a response."""
    errors = list(getattr(response, "errors", None) or [])
    return errors[0].message if errors else default


def _blade(managers=(), listing=None, read=None, test=None, write=None):
    """An array that holds the given SNMP managers.

    listing, read, test and write replace the answer to the list of the
    managers, to the read of one manager by name, to the manager test and
    to every POST, PATCH and DELETE.

    A manager is read by the exact spelling of its name, and the names are
    unique without regard to case: a create of another spelling of a name
    the array holds is refused.
    """
    managers = list(managers)
    blade = Mock()

    def post_snmp_managers(names=None, snmp_manager=None):
        if write is not None:
            return write
        for mgr in managers:
            if mgr.name.lower() == names[0].lower():
                return _error(EXISTS.format(mgr.name))
        return _valid([])

    def get_snmp_managers(names=None):
        if names is None:
            return listing if listing is not None else _valid(managers)
        if read is not None:
            return read
        found = [mgr for mgr in managers if mgr.name in names]
        if len(found) != len(names):
            return _error("Manager {0} does not exist.".format(names[0]))
        return _valid(found)

    blade.get_snmp_managers.side_effect = get_snmp_managers
    blade.get_snmp_managers_test.return_value = (
        test if test is not None else _valid([_component()])
    )
    blade.post_snmp_managers.side_effect = post_snmp_managers
    for call in ("patch_snmp_managers", "delete_snmp_managers"):
        getattr(blade, call).return_value = write if write is not None else _valid([])
    return blade


def _run(module, blade, sdk=True):
    """Run main() against the stand-ins and return how the module ended.

    The SDK models are replaced by functions that return their keyword
    arguments, so the body of a POST or a PATCH can be compared.
    """
    with ExitStack() as stack:
        module.ansible_module = stack.enter_context(
            patch(MOD + ".AnsibleModule", return_value=module)
        )
        stack.enter_context(patch(MOD + ".purefb_argument_spec", return_value={}))
        module.get_system = stack.enter_context(
            patch(MOD + ".get_system", return_value=blade)
        )
        stack.enter_context(
            patch(MOD + ".get_error_message", side_effect=_error_message)
        )
        stack.enter_context(patch(MOD + ".HAS_PYPURECLIENT", sdk))
        for model in ("SnmpManager", "SnmpV2c", "SnmpV3"):
            stack.enter_context(
                patch(MOD + "." + model, side_effect=lambda **kwargs: kwargs)
            )
        outcome = None
        try:
            main()
        except ExitJson:
            outcome = "exit"
        except FailJson:
            outcome = "fail"
    assert outcome is not None, "main() ended without exit_json or fail_json"
    return outcome


def _failure(module):
    """The message of the single fail_json call of a run that failed."""
    module.fail_json.assert_called_once()
    module.exit_json.assert_not_called()
    return module.fail_json.call_args[1]["msg"]


def _result(module):
    """The keyword arguments of the single exit_json call of a run."""
    module.exit_json.assert_called_once()
    module.fail_json.assert_not_called()
    return module.exit_json.call_args[1]


def _no_write(blade):
    blade.post_snmp_managers.assert_not_called()
    blade.patch_snmp_managers.assert_not_called()
    blade.delete_snmp_managers.assert_not_called()


def _nothing_sent(blade):
    """No write, and no test trap either."""
    _no_write(blade)
    blade.get_snmp_managers_test.assert_not_called()


class TestPurefbSnmpMgrRefusedList:
    """A list of the SNMP managers the array refuses or fails is reported."""

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("state", STATES)
    def test_refused_list_reports_the_answer_of_the_array(self, state, check_mode):
        """An identity that may not read the SNMP managers is refused."""
        module = _module(check_mode=check_mode, state=state)
        blade = _blade(listing=_error())
        assert _run(module, blade) == "fail"
        assert _failure(module) == LIST_FAILED.format(REFUSED)
        blade.get_snmp_managers.assert_called_once_with()
        _nothing_sent(blade)

    @pytest.mark.parametrize("status_code", [429, 500, 503])
    @pytest.mark.parametrize("state", STATES)
    def test_failed_list_without_a_message(self, state, status_code):
        """An answer that carries no error message is reported all the same."""
        module = _module(state=state)
        blade = _blade(listing=_error(None, status_code=status_code))
        assert _run(module, blade) == "fail"
        assert _failure(module) == LIST_FAILED.format("Unknown error")
        _nothing_sent(blade)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("state", STATES)
    def test_refused_list_with_a_realm_style_name(self, state, check_mode):
        """The refusal is reported whatever the form of the name."""
        module = _module(check_mode=check_mode, state=state, name="realm1::manager1")
        blade = _blade(listing=_error())
        assert _run(module, blade) == "fail"
        assert _failure(module) == LIST_FAILED.format(REFUSED)
        _nothing_sent(blade)

    @pytest.mark.parametrize("version", ["v2c", "v3"])
    def test_refused_list_on_a_create(self, version):
        """A create is not attempted behind a list the array refused."""
        module = _module(
            version=version, community="public", user="snmpuser", host="192.0.2.10"
        )
        blade = _blade(listing=_error())
        assert _run(module, blade) == "fail"
        assert _failure(module) == LIST_FAILED.format(REFUSED)
        _nothing_sent(blade)


class TestPurefbSnmpMgrTest:
    """state=test runs the manager test and returns its results."""

    @pytest.mark.parametrize("test", [None, _error()])
    @pytest.mark.parametrize("manager", [_v2c_manager, _v3_manager])
    def test_check_mode_sends_no_test_trap(self, manager, test):
        """The test sends a trap, so check mode returns no result.

        Nothing is asked of the array for the test, whatever its answer
        would have been. The key test_response stays, as an empty list, and
        a message says that nothing was sent.
        """
        module = _module(check_mode=True, state="test")
        blade = _blade([_v2c_manager("manager0"), manager()], test=test)
        assert _run(module, blade) == "exit"
        assert _result(module) == {
            "changed": False,
            "test_response": [],
            "msg": NOT_TESTED.format("manager1"),
        }
        blade.get_snmp_managers.assert_called_once_with()
        _nothing_sent(blade)

    @pytest.mark.parametrize("manager", [_v2c_manager, _v3_manager])
    def test_refused_test_reports_the_answer_of_the_array(self, manager):
        """The managers were listed, the test itself is refused."""
        module = _module(state="test")
        blade = _blade([manager()], test=_error())
        assert _run(module, blade) == "fail"
        assert _failure(module) == TEST_FAILED.format("manager1", REFUSED)
        blade.get_snmp_managers_test.assert_called_once_with(names=["manager1"])
        _no_write(blade)

    @pytest.mark.parametrize("status_code", [429, 500, 503])
    def test_failed_test_without_a_message(self, status_code):
        module = _module(state="test")
        blade = _blade([_v2c_manager()], test=_error(None, status_code=status_code))
        assert _run(module, blade) == "fail"
        assert _failure(module) == TEST_FAILED.format("manager1", "Unknown error")
        _no_write(blade)

    def test_results_are_returned(self):
        module = _module(state="test")
        blade = _blade([_v2c_manager("manager0"), _v2c_manager()])
        assert _run(module, blade) == "exit"
        assert _result(module) == {"changed": False, "test_response": [_reported()]}
        blade.get_snmp_managers_test.assert_called_once_with(names=["manager1"])
        _no_write(blade)

    def test_failed_result_is_returned(self):
        """A test the array ran and that did not succeed is a result."""
        failed = _component(
            enabled=False, success=False, result_details="Failed to send the trap."
        )
        module = _module(state="test")
        blade = _blade([_v2c_manager()], test=_valid([_component(), failed]))
        assert _run(module, blade) == "exit"
        assert _result(module) == {
            "changed": False,
            "test_response": [
                _reported(),
                _reported(
                    enabled="false",
                    success="false",
                    result_details="Failed to send the trap.",
                ),
            ],
        }

    def test_no_results(self):
        module = _module(state="test")
        blade = _blade([_v2c_manager()], test=_valid([]))
        assert _run(module, blade) == "exit"
        assert _result(module) == {"changed": False, "test_response": []}

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("name", OTHER_NAMES)
    def test_manager_that_is_not_configured(self, name, check_mode):
        """No test is run for a name the array does not hold."""
        module = _module(check_mode=check_mode, state="test", name=name)
        blade = _blade([_v2c_manager()])
        assert _run(module, blade) == "fail"
        assert _failure(module) == NOT_CONFIGURED.format(name)
        _nothing_sent(blade)


V3_PARAMS = {
    "version": "v3",
    "host": "192.0.2.12",
    "user": "snmpuser",
    "auth_protocol": "SHA",
    "auth_passphrase": "auth-passphrase",
    "privacy_protocol": "AES",
    "privacy_passphrase": "privacy-passphrase",
}
V3_BODY = {
    "host": "192.0.2.12",
    "notification": "trap",
    "version": "v3",
    "v3": {
        "auth_protocol": "SHA",
        "auth_passphrase": "auth-passphrase",
        "privacy_protocol": "AES",
        "privacy_passphrase": "privacy-passphrase",
        "user": "snmpuser",
    },
}


def _v3_params(**changes):
    """The parameters of the v3 manager with some of them replaced."""
    params = dict(V3_PARAMS)
    params.update(changes)
    return params


class TestPurefbSnmpMgrCreate:
    """state=present for a name the array does not hold creates the manager."""

    V2C_BODY = {
        "host": "192.0.2.10",
        "notification": "trap",
        "version": "v2c",
        "v2c": {"community": "public"},
    }

    @pytest.mark.parametrize("name", ["manager1", "manager2"])
    def test_create_v2c(self, name):
        """The manager is created next to the managers that exist."""
        module = _module(
            name=name, version="v2c", community="public", host="192.0.2.10"
        )
        other = "manager0" if name == "manager1" else "manager1"
        blade = _blade([_v2c_manager(other)])
        assert _run(module, blade) == "exit"
        assert _result(module) == {"changed": True}
        blade.post_snmp_managers.assert_called_once_with(
            names=[name], snmp_manager=self.V2C_BODY
        )
        blade.patch_snmp_managers.assert_not_called()
        blade.delete_snmp_managers.assert_not_called()

    def test_realm_style_name_is_sent_as_given(self):
        """The module has no rule for a realm-style name: the array decides."""
        module = _module(
            name="realm1::manager1",
            version="v2c",
            community="public",
            host="192.0.2.10",
        )
        blade = _blade([_v2c_manager()])
        _run(module, blade)
        blade.post_snmp_managers.assert_called_once_with(
            names=["realm1::manager1"], snmp_manager=self.V2C_BODY
        )
        blade.patch_snmp_managers.assert_not_called()
        blade.delete_snmp_managers.assert_not_called()

    def test_create_v3(self):
        module = _module(**V3_PARAMS)
        blade = _blade()
        assert _run(module, blade) == "exit"
        assert _result(module) == {"changed": True}
        blade.post_snmp_managers.assert_called_once_with(
            names=["manager1"], snmp_manager=V3_BODY
        )

    @pytest.mark.parametrize("version", ["v2c", "v3"])
    def test_create_in_check_mode_sends_nothing(self, version):
        module = _module(
            check_mode=True,
            version=version,
            community="public",
            user="snmpuser",
            host="192.0.2.10",
        )
        blade = _blade()
        assert _run(module, blade) == "exit"
        assert _result(module) == {"changed": True}
        _nothing_sent(blade)

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_create_needs_a_version(self, check_mode):
        module = _module(check_mode=check_mode, host="192.0.2.10")
        blade = _blade()
        assert _run(module, blade) == "fail"
        assert _failure(module) == "SNMP version required to create a new manager"
        _nothing_sent(blade)

    @pytest.mark.parametrize("version", ["v2c", "v3"])
    def test_refused_create_reports_the_answer_of_the_array(self, version):
        module = _module(
            version=version, community="public", user="snmpuser", host="192.0.2.10"
        )
        blade = _blade(write=_error())
        assert _run(module, blade) == "fail"
        assert _failure(module) == CREATE_FAILED.format(version, REFUSED)
        blade.post_snmp_managers.assert_called_once()


class TestPurefbSnmpMgrUpdate:
    """state=present for a manager the array holds changes what differs."""

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "params",
        [
            {},
            {"host": "192.0.2.10"},
            {"version": "v2c", "community": "public", "host": "192.0.2.10"},
            {"version": "v2c", "community": "another", "host": "192.0.2.10"},
        ],
    )
    def test_v2c_values_the_array_holds_report_no_change(self, params, check_mode):
        """The masked community string is never a difference."""
        module = _module(check_mode=check_mode, **params)
        blade = _blade([_v2c_manager("manager0"), _v2c_manager()])
        assert _run(module, blade) == "exit"
        assert _result(module) == {"changed": False}
        blade.get_snmp_managers.assert_called_with(names=["manager1"])
        _nothing_sent(blade)

    @pytest.mark.parametrize("community", [None, "public"])
    def test_v2c_host_change(self, community):
        """The community string is sent with a change when the task gives it."""
        module = _module(host="192.0.2.11", community=community)
        blade = _blade([_v2c_manager()])
        assert _run(module, blade) == "exit"
        assert _result(module) == {"changed": True}
        blade.patch_snmp_managers.assert_called_once_with(
            names=["manager1"],
            snmp_manager={
                "host": "192.0.2.11",
                "notification": "trap",
                "version": "v2c",
                "v2c": {"community": community} if community else None,
            },
        )
        blade.post_snmp_managers.assert_not_called()
        blade.delete_snmp_managers.assert_not_called()

    def test_v2c_notification_change(self):
        module = _module(notification="inform")
        blade = _blade([_v2c_manager()])
        assert _run(module, blade) == "exit"
        assert _result(module) == {"changed": True}
        body = blade.patch_snmp_managers.call_args[1]["snmp_manager"]
        assert body["notification"] == "inform"
        assert body["host"] == "192.0.2.10"

    @pytest.mark.parametrize("manager", [_v2c_manager, _v3_manager])
    def test_change_in_check_mode_sends_nothing(self, manager):
        module = _module(check_mode=True, host="192.0.2.99")
        blade = _blade([manager()])
        assert _run(module, blade) == "exit"
        assert _result(module) == {"changed": True}
        _nothing_sent(blade)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("params", [{}, V3_PARAMS])
    def test_v3_values_the_array_holds_report_no_change(self, params, check_mode):
        """The masked passphrases are never a difference."""
        module = _module(check_mode=check_mode, **params)
        blade = _blade([_v3_manager()])
        assert _run(module, blade) == "exit"
        assert _result(module) == {"changed": False}
        _nothing_sent(blade)

    def test_v3_user_change(self):
        module = _module(**_v3_params(user="another"))
        blade = _blade([_v3_manager()])
        assert _run(module, blade) == "exit"
        assert _result(module) == {"changed": True}
        blade.patch_snmp_managers.assert_called_once_with(
            names=["manager1"],
            snmp_manager=dict(V3_BODY, v3=dict(V3_BODY["v3"], user="another")),
        )

    def test_v2c_manager_becomes_v3(self):
        module = _module(**V3_PARAMS)
        blade = _blade([_v2c_manager()])
        assert _run(module, blade) == "exit"
        assert _result(module) == {"changed": True}
        blade.patch_snmp_managers.assert_called_once_with(
            names=["manager1"], snmp_manager=V3_BODY
        )

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_refused_read_of_the_manager(self, check_mode):
        """The manager was listed, its read by name is refused."""
        module = _module(check_mode=check_mode, host="192.0.2.11")
        blade = _blade([_v2c_manager()], read=_error())
        assert _run(module, blade) == "fail"
        assert _failure(module) == GET_FAILED.format("manager1", REFUSED)
        _nothing_sent(blade)

    @pytest.mark.parametrize("manager", [_v2c_manager, _v3_manager])
    def test_refused_update_reports_the_answer_of_the_array(self, manager):
        module = _module(host="192.0.2.99")
        blade = _blade([manager()], write=_error())
        assert _run(module, blade) == "fail"
        version = manager().version
        assert _failure(module) == UPDATE_FAILED.format(version, REFUSED)
        blade.patch_snmp_managers.assert_called_once()


class TestPurefbSnmpMgrDelete:
    """state=absent deletes the manager the array holds under that name."""

    @pytest.mark.parametrize("manager", [_v2c_manager, _v3_manager])
    def test_delete(self, manager):
        module = _module(state="absent")
        blade = _blade([_v2c_manager("manager0"), manager()])
        assert _run(module, blade) == "exit"
        assert _result(module) == {"changed": True}
        blade.delete_snmp_managers.assert_called_once_with(names=["manager1"])
        blade.post_snmp_managers.assert_not_called()
        blade.patch_snmp_managers.assert_not_called()

    def test_delete_in_check_mode_sends_nothing(self):
        module = _module(check_mode=True, state="absent")
        blade = _blade([_v2c_manager()])
        assert _run(module, blade) == "exit"
        assert _result(module) == {"changed": True}
        _nothing_sent(blade)

    def test_refused_delete_reports_the_answer_of_the_array(self):
        module = _module(state="absent")
        blade = _blade([_v2c_manager()], write=_error())
        assert _run(module, blade) == "fail"
        assert _failure(module) == DELETE_FAILED.format(REFUSED)
        blade.delete_snmp_managers.assert_called_once_with(names=["manager1"])

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("name", OTHER_NAMES)
    def test_manager_that_is_not_configured(self, name, check_mode):
        """Another name or a realm-style name deletes nothing."""
        module = _module(check_mode=check_mode, state="absent", name=name)
        blade = _blade([_v2c_manager()])
        assert _run(module, blade) == "exit"
        assert _result(module) == {"changed": False}
        _nothing_sent(blade)

    def test_no_managers_at_all(self):
        module = _module(state="absent")
        blade = _blade()
        assert _run(module, blade) == "exit"
        assert _result(module) == {"changed": False}
        _nothing_sent(blade)


class TestPurefbSnmpMgrOtherSpelling:
    """A name that differs only in letter case from a stored manager.

    The array reads a manager by the exact spelling of its name and takes
    no second spelling of a name it holds, so the module refuses the name
    once the managers are listed: check mode and the real run agree. A
    removal is not refused: the array holds no manager of that name, so
    there is nothing to remove.
    """

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("state", NOT_REMOVING)
    @pytest.mark.parametrize("stored, name", OTHER_SPELLINGS)
    def test_other_spelling_is_refused(self, stored, name, state, check_mode):
        module = _module(check_mode=check_mode, state=state, name=name)
        blade = _blade([_v2c_manager("manager0"), _v2c_manager(stored)])
        assert _run(module, blade) == "fail"
        assert _failure(module) == STORED_AS.format(name, stored)
        blade.get_snmp_managers.assert_called_once_with()
        _nothing_sent(blade)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "params",
        [
            {"version": "v2c", "community": "public", "host": "192.0.2.10"},
            V3_PARAMS,
            {"host": "192.0.2.99"},
        ],
    )
    @pytest.mark.parametrize("stored, name", OTHER_SPELLINGS)
    def test_other_spelling_is_not_created_or_changed(
        self, stored, name, params, check_mode
    ):
        """No create is sent for the array to refuse, and no change either."""
        module = _module(check_mode=check_mode, name=name, **params)
        blade = _blade([_v3_manager(stored)])
        assert _run(module, blade) == "fail"
        assert _failure(module) == STORED_AS.format(name, stored)
        blade.get_snmp_managers.assert_called_once_with()
        _nothing_sent(blade)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("state", STATES)
    def test_refused_list_comes_first(self, state, check_mode):
        """The spelling cannot be judged behind a list the array refused."""
        module = _module(check_mode=check_mode, state=state, name="MANAGER1")
        blade = _blade([_v2c_manager()], listing=_error())
        assert _run(module, blade) == "fail"
        assert _failure(module) == LIST_FAILED.format(REFUSED)
        _nothing_sent(blade)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("stored", ["manager1", "Manager1", "MANAGER1"])
    def test_stored_spelling_is_accepted(self, stored, check_mode):
        """The manager is found under the spelling the array holds."""
        module = _module(check_mode=check_mode, state="absent", name=stored)
        blade = _blade([_v2c_manager("manager0"), _v2c_manager(stored)])
        assert _run(module, blade) == "exit"
        assert _result(module) == {"changed": True}
        if check_mode:
            _nothing_sent(blade)
        else:
            blade.delete_snmp_managers.assert_called_once_with(names=[stored])


class TestPurefbSnmpMgrChecks:
    """What the module settles before any request for a manager."""

    @pytest.mark.parametrize("state", STATES)
    def test_missing_sdk(self, state):
        module = _module(state=state)
        blade = _blade([_v2c_manager()])
        assert _run(module, blade, sdk=False) == "fail"
        assert _failure(module) == "py-pure-client SDK is required for this module"
        blade.get_snmp_managers.assert_not_called()
        _nothing_sent(blade)

    @pytest.mark.parametrize("passphrase", ["short", "x" * 33])
    def test_auth_passphrase_length(self, passphrase):
        module = _module(**_v3_params(auth_passphrase=passphrase))
        blade = _blade()
        assert _run(module, blade) == "fail"
        assert _failure(module) == AUTH_LENGTH
        _nothing_sent(blade)

    @pytest.mark.parametrize("passphrase", ["short", "x" * 64])
    def test_privacy_passphrase_length(self, passphrase):
        module = _module(**_v3_params(privacy_passphrase=passphrase))
        blade = _blade()
        assert _run(module, blade) == "fail"
        assert _failure(module) == PRIVACY_LENGTH
        _nothing_sent(blade)

    @pytest.mark.parametrize(
        "value, readable",
        [(None, None), (MASKED, None), ("*", None), ("public", "public"), ("", "")],
    )
    def test_masked_value_is_not_readable(self, value, readable):
        assert _readable(value) == readable


class TestPurefbSnmpMgrRemovalName:
    """state=absent removes the one manager that the task names, or nothing."""

    def test_module_runs_with_the_name_helpers_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        for helper in ("absent_unless_one_object_name", "same_object_name"):
            assert getattr(sys.modules[MOD], helper) is getattr(real_common, helper)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "name",
        ["manager1,manager2", "manager1,", ",manager1", "manager*", "manager1*", "*"],
    )
    def test_list_or_pattern_removes_nothing(self, name, check_mode):
        module = _module(check_mode=check_mode, state="absent", name=name)
        blade = _blade([_v2c_manager(), _v2c_manager("manager2")])
        assert _run(module, blade) == "exit"
        assert _result(module) == {"changed": False}
        module.warn.assert_called_once_with(LIST_OR_PATTERN.format(name))
        module.get_system.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("name", ["", " ", "   "])
    def test_empty_name_removes_nothing(self, name, check_mode):
        module = _module(check_mode=check_mode, state="absent", name=name)
        blade = _blade([_v2c_manager()])
        assert _run(module, blade) == "exit"
        assert _result(module) == {"changed": False}
        module.warn.assert_called_once_with(EMPTY_NAME.format(name))
        module.get_system.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("state", NOT_REMOVING)
    def test_only_a_removing_task_is_settled_by_its_name(self, state):
        """A list is the name of no manager to the other states, as before."""
        module = _module(check_mode=True, state=state, name="manager1,manager2")
        blade = _blade([_v2c_manager(), _v2c_manager("manager2")])
        _run(module, blade)
        module.warn.assert_not_called()
        module.get_system.assert_called_once()
        blade.get_snmp_managers.assert_called_once_with()

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "stored, name",
        OTHER_SPELLINGS + [("manager1", " manager1 "), ("Manager1", " MANAGER1")],
    )
    def test_other_spelling_removes_nothing(self, stored, name, check_mode):
        """The array holds no manager of that name; the one it holds stays."""
        module = _module(check_mode=check_mode, state="absent", name=name)
        blade = _blade([_v2c_manager("manager0"), _v2c_manager(stored)])
        assert _run(module, blade) == "exit"
        assert _result(module) == {"changed": False}
        module.warn.assert_called_once_with(NOT_REMOVED.format(name, stored))
        blade.get_snmp_managers.assert_called_once_with()
        _nothing_sent(blade)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("name", OTHER_NAMES + ["manager", "manager11"])
    def test_missing_manager_is_unchanged_without_a_warning(self, name, check_mode):
        module = _module(check_mode=check_mode, state="absent", name=name)
        blade = _blade([_v2c_manager()])
        assert _run(module, blade) == "exit"
        assert _result(module) == {"changed": False}
        module.warn.assert_not_called()
        _nothing_sent(blade)

    def test_named_manager_is_removed_without_a_warning(self):
        module = _module(state="absent")
        blade = _blade([_v2c_manager(), _v2c_manager("Manager2")])
        assert _run(module, blade) == "exit"
        assert _result(module) == {"changed": True}
        module.warn.assert_not_called()
        blade.delete_snmp_managers.assert_called_once_with(names=["manager1"])


# Option values that a create or a change is refused for. The passphrases
# are too short, too long or lack their protocol; a version lacks what it
# needs.
SECRET = "a-passphrase-of-forty-characters-0123456"
V3 = {"version": "v3", "host": "192.0.2.12", "user": "user1"}
UNUSABLE = [
    dict(V3, auth_protocol="SHA", auth_passphrase="short"),
    dict(V3, auth_protocol="SHA", auth_passphrase=SECRET),
    dict(V3, privacy_protocol="AES", privacy_passphrase="short"),
    {"version": "v2c"},
    {"version": "v2c", "community": "public"},
    {"version": "v3"},
    {"version": "v3", "host": "192.0.2.12"},
    {"auth_passphrase": SECRET},
    {"privacy_passphrase": SECRET},
    {"auth_protocol": "MD5"},
]


class TestPurefbSnmpMgrRemovalValues:
    """What decides nothing for a removal does not fail it."""

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("values", UNUSABLE)
    def test_values_do_not_fail_a_removal(self, values, check_mode):
        module = _module(check_mode=check_mode, state="absent", **values)
        blade = _blade([_v2c_manager()])
        assert _run(module, blade) == "exit"
        assert _result(module) == {"changed": True}
        module.warn.assert_not_called()
        if check_mode:
            _nothing_sent(blade)
        else:
            blade.delete_snmp_managers.assert_called_once_with(names=["manager1"])

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("values", UNUSABLE)
    def test_values_do_not_fail_a_removal_of_nothing(self, values, check_mode):
        module = _module(check_mode=check_mode, state="absent", **values)
        blade = _blade([_v2c_manager("manager2")])
        assert _run(module, blade) == "exit"
        assert _result(module) == {"changed": False}
        module.warn.assert_not_called()
        _nothing_sent(blade)

    @pytest.mark.parametrize("state", NOT_REMOVING)
    @pytest.mark.parametrize("values", UNUSABLE)
    def test_values_still_fail_the_other_states(self, values, state):
        module = _module(state=state, **values)
        blade = _blade([_v2c_manager("manager2")])
        assert _run(module, blade) == "fail"
        message = _failure(module)
        assert SECRET not in message and "short" not in message
        _nothing_sent(blade)

    @pytest.mark.parametrize("state", NOT_REMOVING)
    @pytest.mark.parametrize(
        "values, message",
        [
            (
                {"version": "v2c"},
                "version is v2c but all of the following are missing: community, host",
            ),
            (
                {"version": "v2c", "community": "public"},
                "version is v2c but all of the following are missing: host",
            ),
            (
                {"version": "v3", "host": "192.0.2.12"},
                "version is v3 but all of the following are missing: user",
            ),
            (
                {"auth_passphrase": SECRET},
                "parameters are required together: auth_passphrase, auth_protocol",
            ),
            (
                {"privacy_protocol": "AES"},
                "parameters are required together: privacy_passphrase, "
                "privacy_protocol",
            ),
        ],
    )
    def test_missing_options_are_named_before_the_array_is_contacted(
        self, values, message, state
    ):
        module = _module(state=state, **values)
        blade = _blade([_v2c_manager()])
        assert _run(module, blade) == "fail"
        assert _failure(module) == message
        module.get_system.assert_not_called()
        assert blade.mock_calls == []

    def test_the_argument_check_is_left_to_the_module(self):
        """It depends on the state, which the argument specification cannot say."""
        module = _module(state="absent")
        blade = _blade()
        assert _run(module, blade) == "exit"
        kwargs = module.ansible_module.call_args[1]
        assert kwargs == {"supports_check_mode": True}


# The options that hold a secret: the community string of SNMP v2c and the
# passphrases of SNMP v3.
SECRET_OPTIONS = ["auth_passphrase", "community", "privacy_passphrase"]
COMMUNITY = "a-made-up-community-string"


class TestPurefbSnmpMgrSecrets:
    """The secrets of a task stay out of its invocation and its messages."""

    def _spec(self):
        module = _module(state="absent")
        assert _run(module, _blade()) == "exit"
        return module.ansible_module.call_args[0][0]

    def test_every_secret_option_is_no_log(self):
        spec = self._spec()
        marked = sorted(option for option in spec if spec[option].get("no_log"))
        assert marked == SECRET_OPTIONS

    @pytest.mark.parametrize("option", SECRET_OPTIONS)
    def test_secret_option_is_a_no_log_string(self, option):
        assert self._spec()[option] == {"type": "str", "no_log": True}

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("state", STATES)
    @pytest.mark.parametrize(
        "name, refused",
        [
            ("manager1", False),
            ("manager1", True),
            ("MANAGER1", False),
            ("manager2", True),
        ],
    )
    def test_community_is_in_no_message_warning_or_result(
        self, name, refused, state, check_mode
    ):
        module = _module(
            check_mode=check_mode,
            state=state,
            name=name,
            version="v2c",
            community=COMMUNITY,
            host="192.0.2.99",
        )
        blade = _blade([_v2c_manager()], write=_error() if refused else None)
        _run(module, blade)
        said = module.fail_json.call_args_list + module.exit_json.call_args_list
        said += module.warn.call_args_list
        assert said
        assert COMMUNITY not in repr(said)
