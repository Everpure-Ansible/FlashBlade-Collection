# Copyright: (c) 2026, Everpure Ansible Team <pure-ansible-team@everpuredata.com>
# GNU General Public License v3.0+ (see COPYING.GPLv3 or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Unit tests for purefb_lag module."""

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

from ansible.module_utils.common.validation import check_type_list

from plugins.modules.purefb_lag import main, normalize_port

MOD = "plugins.modules.purefb_lag"
REFUSED = "Operation not permitted."
READ_FAILED = "Failed to read LAG {0}. Error: {1}"
LIST_FAILED = "Failed to read the LAGs. Error: {0}"
IN_USE = "Selected port {0} is currently in use by another LAG."
PRECONFIGURED = "Preconfigured Link Aggregation Group cannot be deleted"
ONE_NAME = (
    "name must be the name of one Link Aggregation Group: in {0} "
    "the array reads a comma as a separator of names."
)
NO_PORTS = (
    "ports must name at least one port when state is present, and no entry "
    "may be empty: the ports given replace the ports of Link Aggregation "
    "Group {0}."
)
UPLINK_PORTS = ["CH1.ETH1", "CH1.ETH2", "CH1.ETH3", "CH1.ETH4"]
# Every way a task can give ports without naming a port in each entry.
NO_PORT_FORMS = [
    [],
    None,
    [""],
    [" "],
    ["\t"],
    ["", ""],
    ["CH1.ETH5", ""],
    ["", "CH1.ETH5"],
    ["CH1.ETH5", " ", "CH1.ETH6"],
]
# The same given as a string, which Ansible splits at each comma.
NO_PORT_STRINGS = ["", " ", ",", "CH1.ETH5,", ",CH1.ETH5", "CH1.ETH5, ,CH1.ETH6"]


class ExitJson(Exception):
    """Raised by the exit_json stand-in: the real one ends the module."""


class FailJson(Exception):
    """Raised by the fail_json stand-in: the real one ends the module."""


def _module(check_mode=False, **params):
    module = Mock()
    module.params = {"name": "uplink", "state": "present", "ports": None}
    module.params.update(params)
    module.check_mode = check_mode
    module.exit_json = Mock(side_effect=ExitJson)
    module.fail_json = Mock(side_effect=FailJson)
    return module


def _expand(ports):
    """The port names the array reports for CHx.ETHy chassis ports."""
    chassis = [port.split(".") for port in ports]
    return [
        "{0}.{1}.{2}".format(ch, fm, eth)
        for fm in ("FM1", "FM2")
        for ch, eth in chassis
    ]


def _lag(name, ports):
    """A LAG as the array returns it; ports are CHx.ETHy chassis ports."""
    members = _expand(ports)
    return SimpleNamespace(
        id="10000000-0000-4000-8000-00000000000{0}".format(len(name) % 10),
        name=name,
        lag_speed=100000000000 * len(members),
        mac_address="24:a9:37:00:00:01",
        port_speed=100000000000,
        ports=[
            SimpleNamespace(
                id="20000000-0000-4000-8000-0000000000{0:02d}".format(index),
                name=member,
                resource_type="hardware",
            )
            for index, member in enumerate(members)
        ],
        status="healthy",
    )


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


def _blade(lags=None, named_read=None, list_read=None, write=None):
    """An array holding LAG uplink with its four chassis port pairs.

    lags replaces the LAGs the array holds. A read by name answers as the
    array does: a comma separates names, white space around a name is
    ignored, the letter case counts, a LAG the array does not hold answers
    400 "LAG <name> does not exist." and no name at all 400 "Missing or
    invalid parameter.". named_read and list_read replace the answer of the
    read with and without a name, write the answer of POST, PATCH and DELETE.
    """
    held = {lag.name: lag for lag in (lags or [_lag("uplink", UPLINK_PORTS)])}
    blade = Mock()

    def _get(**kwargs):
        names = kwargs.get("names")
        if names is None:
            if list_read is not None:
                return list_read
            return _valid(held.values())
        if named_read is not None:
            return named_read
        asked = [name.strip() for name in ",".join(names).split(",")]
        asked = list(dict.fromkeys(name for name in asked if name))
        if not asked:
            return _error("Missing or invalid parameter.")
        for name in asked:
            if name not in held:
                return _error("LAG {0} does not exist.".format(name))
        return _valid([held[name] for name in asked])

    def _written(**kwargs):
        if write is not None:
            return write
        body = kwargs["link_aggregation_group"]
        chassis = sorted(
            set(
                "{0}.{2}".format(*ref["name"].split("."))
                for ref in body["ports"]
                if ".FM1." in ref["name"]
            )
        )
        return _valid([_lag(kwargs["names"][0], chassis)])

    blade.get_link_aggregation_groups.side_effect = _get
    blade.post_link_aggregation_groups.side_effect = _written
    blade.patch_link_aggregation_groups.side_effect = _written
    blade.delete_link_aggregation_groups.return_value = (
        write if write is not None else _valid([])
    )
    return blade


def _run(module, blade, sdk=True):
    """Run main() against the stand-ins and return how the module ended.

    Reference and LinkAggregationGroup are replaced by functions that return
    their keyword arguments, so the body of a POST or PATCH can be compared.
    """
    with ExitStack() as stack:
        ansible_module = stack.enter_context(
            patch(MOD + ".AnsibleModule", return_value=module)
        )
        get_system = stack.enter_context(patch(MOD + ".get_system", return_value=blade))
        stack.enter_context(
            patch(MOD + ".get_error_message", side_effect=_error_message)
        )
        stack.enter_context(patch(MOD + ".HAS_PYPURECLIENT", sdk))
        stack.enter_context(
            patch(MOD + ".Reference", side_effect=lambda **kwargs: kwargs)
        )
        stack.enter_context(
            patch(MOD + ".LinkAggregationGroup", side_effect=lambda **kwargs: kwargs)
        )
        outcome = None
        try:
            main()
        except ExitJson:
            outcome = "exit"
        except FailJson:
            outcome = "fail"
    assert outcome is not None, "main() ended without exit_json or fail_json"
    return SimpleNamespace(
        outcome=outcome, ansible_module=ansible_module, get_system=get_system
    )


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
    blade.post_link_aggregation_groups.assert_not_called()
    blade.patch_link_aggregation_groups.assert_not_called()
    blade.delete_link_aggregation_groups.assert_not_called()


def _refs(ports):
    """The port references the module sends for CHx.ETHy chassis ports."""
    return [{"name": name} for port in ports for name in _expand([port])]


class TestPurefbLagNormalizePort:
    """The port names a requested port expands to."""

    def test_chassis_port_expands_to_both_fabric_modules(self):
        assert normalize_port(Mock(), "ch1.eth2") == ["CH1.FM1.ETH2", "CH1.FM2.ETH2"]

    def test_fully_qualified_port_is_used_as_given(self):
        assert normalize_port(Mock(), "ch2.fm1.eth4") == ["CH2.FM1.ETH4"]

    def test_x_port_is_used_as_given(self):
        assert normalize_port(Mock(), "xfm1.eth1") == ["XFM1.ETH1"]

    def test_other_formats_are_refused(self):
        module = _module()
        with pytest.raises(FailJson):
            normalize_port(module, "eth1")
        assert _failure(module) == "Invalid port name ETH1. Format must be CHx.ETHy"


class TestPurefbLagRefusedRead:
    """A read the array refuses or fails is reported, never taken for absent."""

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "params",
        [
            {"name": "uplink", "ports": ["CH1.ETH1"]},
            {"name": "lag2", "ports": ["CH1.ETH9"]},
            {"name": "lag2", "state": "absent"},
            {"name": "uplink", "state": "absent"},
        ],
    )
    def test_refused_lookup_reports_the_answer_of_the_array(self, params, check_mode):
        """An identity that may not read LAGs is refused every read."""
        module = _module(check_mode=check_mode, **params)
        blade = _blade(named_read=_error(), list_read=_error())
        assert _run(module, blade).outcome == "fail"
        assert _failure(module) == READ_FAILED.format(params["name"], REFUSED)
        _no_write(blade)

    @pytest.mark.parametrize("state", ["present", "absent"])
    @pytest.mark.parametrize(
        "message, status_code, reported",
        [
            (REFUSED, 400, REFUSED),
            (None, 429, "Unknown error"),
            (None, 500, "Unknown error"),
        ],
    )
    def test_failed_lookup_is_not_taken_for_absent(
        self, message, status_code, reported, state
    ):
        """Only "does not exist" means absent; the read of all LAGs works."""
        module = _module(name="lag2", state=state, ports=["CH1.ETH9"])
        blade = _blade(named_read=_error(message, status_code=status_code))
        assert _run(module, blade).outcome == "fail"
        assert _failure(module) == READ_FAILED.format("lag2", reported)
        _no_write(blade)

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_refused_list_read_on_create(self, check_mode):
        module = _module(check_mode=check_mode, name="lag2", ports=["CH1.ETH9"])
        blade = _blade(list_read=_error())
        assert _run(module, blade).outcome == "fail"
        assert _failure(module) == LIST_FAILED.format(REFUSED)
        _no_write(blade)

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_refused_list_read_on_update(self, check_mode):
        module = _module(check_mode=check_mode, ports=["CH1.ETH1"])
        blade = _blade(list_read=_error())
        assert _run(module, blade).outcome == "fail"
        assert _failure(module) == LIST_FAILED.format(REFUSED)
        _no_write(blade)

    def test_failed_list_read_without_a_message(self):
        module = _module(name="lag2", ports=["CH1.ETH9"])
        blade = _blade(list_read=_error(None, status_code=500))
        assert _run(module, blade).outcome == "fail"
        assert _failure(module) == LIST_FAILED.format("Unknown error")
        _no_write(blade)

    def test_missing_lag_is_still_absent(self):
        """The array answers "LAG <name> does not exist." for a missing LAG."""
        module = _module(name="lag2", state="absent")
        blade = _blade()
        assert _run(module, blade).outcome == "exit"
        assert _result(module) == {"changed": False}
        _no_write(blade)

    def test_existing_lag_is_read_once_by_name(self):
        module = _module(ports=UPLINK_PORTS)
        blade = _blade()
        assert _run(module, blade).outcome == "exit"
        named = [
            call
            for call in blade.get_link_aggregation_groups.call_args_list
            if "names" in call[1]
        ]
        assert len(named) == 1
        assert named[0][1] == {"names": ["uplink"]}


class TestPurefbLagName:
    """The task names one LAG, in whatever way the array reads the name."""

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "name", ["uplink,uplink", "uplink,", ",uplink", "lag2,uplink", "lag2, lag3"]
    )
    def test_list_of_names_is_refused_before_any_request(self, name, check_mode):
        """The array would read the LAGs lag2 and uplink for lag2,uplink."""
        module = _module(check_mode=check_mode, name=name, ports=["CH1.ETH5"])
        blade = _blade(
            lags=[
                _lag("uplink", UPLINK_PORTS),
                _lag("lag2", ["CH1.ETH5"]),
                _lag("lag3", ["CH1.ETH6"]),
            ]
        )
        assert _run(module, blade).outcome == "fail"
        assert _failure(module) == ONE_NAME.format(name)
        blade.get_link_aggregation_groups.assert_not_called()
        _no_write(blade)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("name", [" uplink", "uplink ", " uplink "])
    def test_preconfigured_lag_with_white_space_is_not_deleted(self, name, check_mode):
        """The array ignores white space around a name: the read finds uplink."""
        module = _module(check_mode=check_mode, name=name, state="absent")
        blade = _blade(lags=[_lag(name.strip(), UPLINK_PORTS)])
        assert _run(module, blade).outcome == "fail"
        assert _failure(module) == PRECONFIGURED
        _no_write(blade)

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_lag_the_array_returned_decides_the_delete(self, check_mode):
        """Whatever the spelling, the preconfigured LAG the read returned stays."""
        module = _module(check_mode=check_mode, name="lag2", state="absent")
        blade = _blade(named_read=_valid([_lag("uplink", UPLINK_PORTS)]))
        assert _run(module, blade).outcome == "fail"
        assert _failure(module) == PRECONFIGURED
        _no_write(blade)

    @pytest.mark.parametrize("name", ["", " "])
    def test_blank_name_reports_the_answer_of_the_array(self, name):
        module = _module(name=name, ports=["CH1.ETH5"])
        blade = _blade()
        assert _run(module, blade).outcome == "fail"
        assert _failure(module) == READ_FAILED.format(
            name, "Missing or invalid parameter."
        )
        _no_write(blade)

    @pytest.mark.parametrize("name", [" lag2 ", "lag2 ", " lag2"])
    def test_white_space_around_a_name_reaches_the_lag(self, name):
        """The read finds the LAG and the delete names it as it is stored."""
        module = _module(name=name, state="absent")
        blade = _blade(lags=[_lag("uplink", UPLINK_PORTS), _lag("lag2", ["CH1.ETH5"])])
        assert _run(module, blade).outcome == "exit"
        blade.delete_link_aggregation_groups.assert_called_once_with(names=["lag2"])
        assert _result(module) == {"changed": True}

    def test_name_in_another_letter_case_is_another_lag(self):
        """The array answers "LAG UPLINK does not exist." beside uplink."""
        module = _module(name="UPLINK", state="absent")
        blade = _blade()
        assert _run(module, blade).outcome == "exit"
        assert _result(module) == {"changed": False}
        _no_write(blade)


class TestPurefbLagNoPorts:
    """state=present names a port in every entry: nothing else is sent."""

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("ports", NO_PORT_FORMS)
    @pytest.mark.parametrize("name", ["uplink", "lag2", "lag3", "realm1::lag2"])
    def test_no_port_is_refused_before_the_array_is_contacted(
        self, name, ports, check_mode
    ):
        """uplink and lag2 exist, so the update is refused as the create is."""
        module = _module(check_mode=check_mode, name=name, ports=ports)
        blade = _blade(lags=[_lag("uplink", UPLINK_PORTS), _lag("lag2", ["CH1.ETH5"])])
        run = _run(module, blade)
        assert run.outcome == "fail"
        assert _failure(module) == NO_PORTS.format(name)
        run.get_system.assert_not_called()
        blade.get_link_aggregation_groups.assert_not_called()
        _no_write(blade)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("given", NO_PORT_STRINGS)
    @pytest.mark.parametrize("name", ["uplink", "lag3"])
    def test_string_without_a_port_is_refused_the_same_way(
        self, name, given, check_mode
    ):
        """The module receives the list Ansible makes of a string."""
        module = _module(check_mode=check_mode, name=name, ports=check_type_list(given))
        blade = _blade()
        run = _run(module, blade)
        assert run.outcome == "fail"
        assert _failure(module) == NO_PORTS.format(name)
        run.get_system.assert_not_called()
        _no_write(blade)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("ports", [[], [""], ["CH1.ETH5", " "]])
    @pytest.mark.parametrize("name", ["uplink", "lag2"])
    def test_no_port_is_refused_whatever_the_array_would_answer(
        self, name, ports, check_mode
    ):
        """An identity that may not read LAGs gets the same refusal."""
        module = _module(check_mode=check_mode, name=name, ports=ports)
        blade = _blade(named_read=_error(), list_read=_error())
        assert _run(module, blade).outcome == "fail"
        assert _failure(module) == NO_PORTS.format(name)
        blade.get_link_aggregation_groups.assert_not_called()
        _no_write(blade)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("ports", [[], None, [""], ["CH1.ETH5", " "]])
    def test_absent_does_not_need_a_port(self, ports, check_mode):
        """ports is not used by state=absent, so it is not judged there."""
        module = _module(
            check_mode=check_mode, name="lag2", state="absent", ports=ports
        )
        blade = _blade(lags=[_lag("uplink", UPLINK_PORTS), _lag("lag2", ["CH1.ETH5"])])
        assert _run(module, blade).outcome == "exit"
        assert _result(module) == {"changed": True}
        if check_mode:
            _no_write(blade)
        else:
            blade.delete_link_aggregation_groups.assert_called_once_with(names=["lag2"])

    @pytest.mark.parametrize("ports", [[], None, [""]])
    def test_absent_of_a_missing_lag_is_unchanged(self, ports):
        module = _module(name="lag3", state="absent", ports=ports)
        blade = _blade()
        assert _run(module, blade).outcome == "exit"
        assert _result(module) == {"changed": False}
        _no_write(blade)

    @pytest.mark.parametrize("ports", [[], None, [""]])
    def test_absent_of_the_preconfigured_lag_stays_refused(self, ports):
        module = _module(state="absent", ports=ports)
        blade = _blade()
        assert _run(module, blade).outcome == "fail"
        assert _failure(module) == PRECONFIGURED
        _no_write(blade)

    @pytest.mark.parametrize("ports", [[], [""]])
    def test_list_of_names_is_refused_first(self, ports):
        module = _module(name="lag2,uplink", ports=ports)
        blade = _blade()
        assert _run(module, blade).outcome == "fail"
        assert _failure(module) == ONE_NAME.format("lag2,uplink")
        blade.get_link_aggregation_groups.assert_not_called()

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_one_port_is_enough(self, check_mode):
        """The smallest list the module accepts reaches the array unchanged."""
        module = _module(check_mode=check_mode, name="lag2", ports=["CH1.ETH5"])
        blade = _blade(
            lags=[_lag("uplink", UPLINK_PORTS), _lag("lag2", ["CH1.ETH5", "CH1.ETH6"])]
        )
        assert _run(module, blade).outcome == "exit"
        assert _result(module)["changed"] is True
        if check_mode:
            _no_write(blade)
        else:
            blade.patch_link_aggregation_groups.assert_called_once_with(
                names=["lag2"],
                link_aggregation_group={"ports": _refs(["CH1.ETH5"])},
            )


class TestPurefbLagCreate:
    """state=present for a LAG the array does not hold."""

    def test_create(self):
        module = _module(name="lag2", ports=["ch1.eth5", "CH1.ETH6"])
        blade = _blade()
        assert _run(module, blade).outcome == "exit"
        blade.post_link_aggregation_groups.assert_called_once_with(
            names=["lag2"],
            link_aggregation_group={"ports": _refs(["CH1.ETH5", "CH1.ETH6"])},
        )
        assert _result(module) == {
            "changed": True,
            "lag": {
                "mac_address": "24:a9:37:00:00:01",
                "port_speed": "100.0Gb/s",
                "lag_speed": "400.0Gb/s",
                "status": "healthy",
            },
        }

    def test_create_check_mode_sends_nothing(self):
        module = _module(check_mode=True, name="lag2", ports=["CH1.ETH5"])
        blade = _blade()
        assert _run(module, blade).outcome == "exit"
        assert _result(module) == {"changed": True, "lag": []}
        _no_write(blade)

    def test_create_removes_duplicate_ports(self):
        module = _module(name="lag2", ports=["CH1.ETH5", "CH1.ETH5"])
        blade = _blade()
        assert _run(module, blade).outcome == "exit"
        body = blade.post_link_aggregation_groups.call_args[1]
        assert body["link_aggregation_group"] == {"ports": _refs(["CH1.ETH5"])}

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_create_with_a_port_of_another_lag_is_refused(self, check_mode):
        module = _module(check_mode=check_mode, name="lag2", ports=["ch1.eth1"])
        blade = _blade()
        assert _run(module, blade).outcome == "fail"
        assert _failure(module) == IN_USE.format("CH1.ETH1")
        _no_write(blade)

    def test_create_with_an_invalid_port_name(self):
        module = _module(name="lag2", ports=["eth5"])
        blade = _blade()
        assert _run(module, blade).outcome == "fail"
        assert _failure(module) == "Invalid port name ETH5. Format must be CHx.ETHy"
        _no_write(blade)

    def test_create_refused_by_the_array(self):
        module = _module(name="lag2", ports=["CH1.ETH5"])
        blade = _blade(write=_error())
        assert _run(module, blade).outcome == "fail"
        assert _failure(module) == "Failed to create LAG lag2. Error: " + REFUSED


class TestPurefbLagUpdate:
    """state=present for a LAG the array holds."""

    @pytest.mark.parametrize(
        "ports",
        [
            UPLINK_PORTS,
            ["ch1.eth4", "ch1.eth3", "ch1.eth2", "ch1.eth1"],
            _expand(UPLINK_PORTS),
        ],
    )
    def test_current_ports_are_unchanged(self, ports):
        module = _module(ports=list(ports))
        blade = _blade()
        assert _run(module, blade).outcome == "exit"
        assert _result(module) == {"changed": False, "lag": []}
        _no_write(blade)

    def test_ports_are_replaced(self):
        module = _module(name="lag2", ports=["CH1.ETH5", "CH1.ETH7"])
        blade = _blade(
            lags=[_lag("uplink", UPLINK_PORTS), _lag("lag2", ["CH1.ETH5", "CH1.ETH6"])]
        )
        assert _run(module, blade).outcome == "exit"
        blade.patch_link_aggregation_groups.assert_called_once_with(
            names=["lag2"],
            link_aggregation_group={"ports": _refs(["CH1.ETH5", "CH1.ETH7"])},
        )
        assert _result(module) == {
            "changed": True,
            "lag": {
                "mac_address": "24:a9:37:00:00:01",
                "port_speed": "100.0Gb/s",
                "lag_speed": "400.0Gb/s",
                "status": "healthy",
            },
        }

    def test_update_check_mode_sends_nothing(self):
        module = _module(check_mode=True, ports=["CH1.ETH1"])
        blade = _blade()
        assert _run(module, blade).outcome == "exit"
        assert _result(module) == {"changed": True, "lag": []}
        _no_write(blade)

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_update_with_a_port_of_another_lag_is_refused(self, check_mode):
        module = _module(check_mode=check_mode, name="lag2", ports=["CH1.ETH4"])
        blade = _blade(lags=[_lag("uplink", UPLINK_PORTS), _lag("lag2", ["CH1.ETH5"])])
        assert _run(module, blade).outcome == "fail"
        assert _failure(module) == IN_USE.format("CH1.ETH4")
        _no_write(blade)

    def test_update_refused_by_the_array(self):
        module = _module(name="lag2", ports=["CH1.ETH6"])
        blade = _blade(
            lags=[_lag("uplink", UPLINK_PORTS), _lag("lag2", ["CH1.ETH5"])],
            write=_error(),
        )
        assert _run(module, blade).outcome == "fail"
        assert _failure(module) == "Failed to update LAG lag2. Error: " + REFUSED


# The ports LAG uplink holds, with white space around a name.
HELD_PORTS_WITH_WHITE_SPACE = [
    [" CH1.ETH1", "CH1.ETH2 ", "\tch1.eth3", " CH1.ETH4 "],
    ["CH1.ETH1\n", "CH1.ETH2", "CH1.ETH3", "CH1.ETH4"],
    check_type_list("CH1.ETH1, CH1.ETH2, CH1.ETH3, CH1.ETH4"),
    check_type_list(", ".join(_expand(UPLINK_PORTS))),
]
# The ports LAG uplink holds, with a port given more than once.
HELD_PORTS_GIVEN_TWICE = [
    ["CH1.ETH1", "ch1.eth1", "CH1.ETH2", "CH1.ETH3", "CH1.ETH4"],
    ["CH1.ETH1", "CH1.FM1.ETH1", "CH1.ETH2", "CH1.ETH3", "CH1.ETH4"],
    ["ch1.fm2.eth1", "CH1.ETH1", "CH1.ETH2", "CH1.ETH3", "CH1.ETH4"],
    _expand(UPLINK_PORTS) + [port.lower() for port in _expand(UPLINK_PORTS)],
    ["CH1.ETH1", " CH1.ETH1", "CH1.ETH2", "CH1.ETH3", "CH1.ETH4"],
]
# Ports given with white space or more than once, and the names sent for them.
PORTS_AND_NAMES_SENT = [
    ([" ch1.eth5 ", "CH1.ETH7\t"], _expand(["CH1.ETH5"]) + _expand(["CH1.ETH7"])),
    (
        check_type_list("CH1.ETH5, CH1.ETH7"),
        _expand(["CH1.ETH5"]) + _expand(["CH1.ETH7"]),
    ),
    (
        ["CH1.ETH5", "ch1.eth5", "CH1.ETH7"],
        _expand(["CH1.ETH5"]) + _expand(["CH1.ETH7"]),
    ),
    (
        ["CH1.ETH5", "CH1.FM2.ETH5", "CH1.ETH7", "ch1.fm1.eth7"],
        _expand(["CH1.ETH5"]) + _expand(["CH1.ETH7"]),
    ),
    (["CH1.FM2.ETH5", "ch1.eth5"], ["CH1.FM2.ETH5", "CH1.FM1.ETH5"]),
    (["ch1.fm1.eth7", "CH1.FM1.ETH7", " CH1.FM1.ETH7"], ["CH1.FM1.ETH7"]),
    (["xfm1.eth1", " XFM1.ETH1"], ["XFM1.ETH1"]),
]


class TestPurefbLagPortNames:
    """White space around a port name is not part of it; a port counts once."""

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "ports", HELD_PORTS_WITH_WHITE_SPACE + HELD_PORTS_GIVEN_TWICE
    )
    def test_ports_the_lag_holds_are_unchanged(self, ports, check_mode):
        module = _module(check_mode=check_mode, ports=list(ports))
        blade = _blade()
        assert _run(module, blade).outcome == "exit"
        assert _result(module) == {"changed": False, "lag": []}
        _no_write(blade)

    @pytest.mark.parametrize("ports, names", PORTS_AND_NAMES_SENT)
    def test_update_sends_each_port_once(self, ports, names):
        module = _module(name="lag2", ports=list(ports))
        blade = _blade(
            lags=[_lag("uplink", UPLINK_PORTS), _lag("lag2", ["CH1.ETH5", "CH1.ETH6"])]
        )
        assert _run(module, blade).outcome == "exit"
        blade.patch_link_aggregation_groups.assert_called_once_with(
            names=["lag2"],
            link_aggregation_group={"ports": [{"name": name} for name in names]},
        )
        assert _result(module)["changed"] is True

    @pytest.mark.parametrize("ports, names", PORTS_AND_NAMES_SENT)
    def test_create_sends_each_port_once(self, ports, names):
        module = _module(name="lag2", ports=list(ports))
        blade = _blade()
        assert _run(module, blade).outcome == "exit"
        blade.post_link_aggregation_groups.assert_called_once_with(
            names=["lag2"],
            link_aggregation_group={"ports": [{"name": name} for name in names]},
        )
        assert _result(module)["changed"] is True

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "ports, named",
        [
            ([" ch1.eth1"], "CH1.ETH1"),
            (["CH1.ETH1\t"], "CH1.ETH1"),
            (check_type_list("CH1.ETH5, CH1.FM2.ETH4"), "CH1.FM2.ETH4"),
        ],
    )
    def test_create_with_white_space_at_a_port_of_another_lag_is_refused(
        self, ports, named, check_mode
    ):
        module = _module(check_mode=check_mode, name="lag2", ports=list(ports))
        blade = _blade()
        assert _run(module, blade).outcome == "fail"
        assert _failure(module) == IN_USE.format(named)
        _no_write(blade)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "ports, named",
        [
            ([" CH1.ETH4"], "CH1.ETH4"),
            (check_type_list("CH1.ETH5, ch1.eth4"), "CH1.ETH4"),
        ],
    )
    def test_update_with_white_space_at_a_port_of_another_lag_is_refused(
        self, ports, named, check_mode
    ):
        module = _module(check_mode=check_mode, name="lag2", ports=list(ports))
        blade = _blade(lags=[_lag("uplink", UPLINK_PORTS), _lag("lag2", ["CH1.ETH5"])])
        assert _run(module, blade).outcome == "fail"
        assert _failure(module) == IN_USE.format(named)
        _no_write(blade)

    @pytest.mark.parametrize("name", ["lag2", "lag3"])
    @pytest.mark.parametrize("ports", [["eth5 "], [" eth5"], ["CH1.ETH9", "\teth5"]])
    def test_invalid_port_name_is_reported_without_its_white_space(self, ports, name):
        """lag2 exists and lag3 does not: update and create answer alike."""
        module = _module(name=name, ports=list(ports))
        blade = _blade(lags=[_lag("uplink", UPLINK_PORTS), _lag("lag2", ["CH1.ETH5"])])
        assert _run(module, blade).outcome == "fail"
        assert _failure(module) == "Invalid port name ETH5. Format must be CHx.ETHy"
        _no_write(blade)

    def test_white_space_inside_a_port_name_is_left_to_the_array(self):
        module = _module(name="lag2", ports=["CH1. ETH5"])
        blade = _blade()
        assert _run(module, blade).outcome == "exit"
        blade.post_link_aggregation_groups.assert_called_once_with(
            names=["lag2"],
            link_aggregation_group={
                "ports": [{"name": "CH1.FM1. ETH5"}, {"name": "CH1.FM2. ETH5"}]
            },
        )

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_port_of_another_lag_given_twice_is_still_refused(self, check_mode):
        module = _module(
            check_mode=check_mode, name="lag2", ports=["ch1.eth1", "CH1.ETH1"]
        )
        blade = _blade()
        assert _run(module, blade).outcome == "fail"
        assert _failure(module) == IN_USE.format("CH1.ETH1")
        _no_write(blade)

    def test_different_ports_stay_different(self):
        """Ports that differ in more than letter case and white space."""
        module = _module(name="lag2", ports=["CH1.ETH5", "CH1.ETH55", "CH2.ETH5"])
        blade = _blade()
        assert _run(module, blade).outcome == "exit"
        body = blade.post_link_aggregation_groups.call_args[1]
        assert body["link_aggregation_group"] == {
            "ports": _refs(["CH1.ETH5", "CH1.ETH55", "CH2.ETH5"])
        }

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "ports, names",
        [
            (
                ["CH1.FM1.ETH5", "ch1.fm1.eth5", "CH1.FM1.ETH6", "CH1.FM2.ETH6"],
                ["CH1.FM1.ETH5", "CH1.FM1.ETH6", "CH1.FM2.ETH6"],
            ),
            (
                ["CH1.ETH5", "ch1.eth5", "CH1.FM1.ETH6", " CH1.FM1.ETH6"],
                ["CH1.FM1.ETH5", "CH1.FM2.ETH5", "CH1.FM1.ETH6"],
            ),
            (
                ["CH1.ETH5", " CH1.FM1.ETH5", "CH1.FM2.ETH5\t", "ch1.eth5"],
                ["CH1.FM1.ETH5", "CH1.FM2.ETH5"],
            ),
        ],
    )
    def test_port_given_twice_does_not_stand_for_a_missing_port(
        self, ports, names, check_mode
    ):
        """As many entries as lag2 holds ports, naming fewer ports."""
        module = _module(check_mode=check_mode, name="lag2", ports=list(ports))
        blade = _blade(
            lags=[_lag("uplink", UPLINK_PORTS), _lag("lag2", ["CH1.ETH5", "CH1.ETH6"])]
        )
        assert _run(module, blade).outcome == "exit"
        assert _result(module)["changed"] is True
        if check_mode:
            _no_write(blade)
        else:
            blade.patch_link_aggregation_groups.assert_called_once_with(
                names=["lag2"],
                link_aggregation_group={"ports": [{"name": name} for name in names]},
            )

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "ports, names",
        [
            (["CH1.FM1.ETH5"], None),
            ([" ch1.fm1.eth5"], None),
            (["CH1.FM1.ETH5", "ch1.fm1.eth5\n"], None),
            (["CH1.ETH5"], ["CH1.FM1.ETH5", "CH1.FM2.ETH5"]),
            (["CH1.FM1.ETH5", "ch1.eth5 "], ["CH1.FM1.ETH5", "CH1.FM2.ETH5"]),
            ([" CH1.FM2.ETH5", "ch1.fm2.eth5"], ["CH1.FM2.ETH5"]),
        ],
    )
    def test_lag_that_holds_the_port_of_one_fabric_module(
        self, ports, names, check_mode
    ):
        """lag2 holds CH1.FM1.ETH5 alone: CH1.ETH5 names that port and its pair."""
        lag2 = _lag("lag2", ["CH1.ETH5"])
        lag2.ports = lag2.ports[:1]
        lag2.lag_speed = lag2.port_speed
        module = _module(check_mode=check_mode, name="lag2", ports=list(ports))
        blade = _blade(lags=[_lag("uplink", UPLINK_PORTS), lag2])
        assert _run(module, blade).outcome == "exit"
        assert _result(module)["changed"] is (names is not None)
        if names is None or check_mode:
            _no_write(blade)
        else:
            blade.patch_link_aggregation_groups.assert_called_once_with(
                names=["lag2"],
                link_aggregation_group={"ports": [{"name": name} for name in names]},
            )

    def test_absent_does_not_read_the_ports(self):
        module = _module(name="lag2", state="absent", ports=[" CH1.ETH5 ", "ch1.eth5"])
        blade = _blade(lags=[_lag("uplink", UPLINK_PORTS), _lag("lag2", ["CH1.ETH5"])])
        assert _run(module, blade).outcome == "exit"
        blade.delete_link_aggregation_groups.assert_called_once_with(names=["lag2"])
        assert _result(module) == {"changed": True}


class TestPurefbLagDelete:
    """state=absent."""

    def test_delete(self):
        module = _module(name="lag2", state="absent")
        blade = _blade(lags=[_lag("uplink", UPLINK_PORTS), _lag("lag2", ["CH1.ETH5"])])
        assert _run(module, blade).outcome == "exit"
        blade.delete_link_aggregation_groups.assert_called_once_with(names=["lag2"])
        assert _result(module) == {"changed": True}

    def test_delete_check_mode_sends_nothing(self):
        module = _module(check_mode=True, name="lag2", state="absent")
        blade = _blade(lags=[_lag("uplink", UPLINK_PORTS), _lag("lag2", ["CH1.ETH5"])])
        assert _run(module, blade).outcome == "exit"
        assert _result(module) == {"changed": True}
        _no_write(blade)

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_preconfigured_lag_is_not_deleted(self, check_mode):
        module = _module(check_mode=check_mode, state="absent")
        blade = _blade()
        assert _run(module, blade).outcome == "fail"
        assert _failure(module) == PRECONFIGURED
        _no_write(blade)

    def test_delete_refused_by_the_array(self):
        module = _module(name="lag2", state="absent")
        blade = _blade(
            lags=[_lag("uplink", UPLINK_PORTS), _lag("lag2", ["CH1.ETH5"])],
            write=_error(),
        )
        assert _run(module, blade).outcome == "fail"
        assert _failure(module) == "Failed to delete LAG lag2. Error: " + REFUSED


class TestPurefbLagMain:
    """Argument handling of main()."""

    def test_missing_sdk(self):
        module = _module(ports=UPLINK_PORTS)
        blade = _blade()
        assert _run(module, blade, sdk=False).outcome == "fail"
        assert _failure(module) == "py-pure-client sdk is required for this module"
        blade.get_link_aggregation_groups.assert_not_called()

    def test_check_mode_is_supported_and_present_needs_ports(self):
        module = _module(ports=UPLINK_PORTS)
        run = _run(module, _blade())
        kwargs = run.ansible_module.call_args[1]
        assert kwargs["supports_check_mode"] is True
        assert kwargs["required_if"] == [["state", "present", ["ports"]]]


ABSENT_WARNING = "name {0!r} is not the name of one object: {1}. Nothing was removed."
A_LIST_OR_PATTERN = "the array reads a comma as a separator of names and * as a pattern"
NO_OBJECT_NAMES = [
    ("lag2,lag3", A_LIST_OR_PATTERN),
    ("lag2, lag3", A_LIST_OR_PATTERN),
    ("lag2,", A_LIST_OR_PATTERN),
    (",lag2", A_LIST_OR_PATTERN),
    ("lag2,lag2", A_LIST_OR_PATTERN),
    ("lag2,uplink", A_LIST_OR_PATTERN),
    ("uplink,", A_LIST_OR_PATTERN),
    ("lag*", A_LIST_OR_PATTERN),
    ("*", A_LIST_OR_PATTERN),
    ("", "it is empty"),
    ("  ", "it is empty"),
    ("lag2\nlag3", "it holds a control character"),
]


def _three_lags():
    return [
        _lag("uplink", UPLINK_PORTS),
        _lag("lag2", ["CH1.ETH5"]),
        _lag("lag3", ["CH1.ETH6"]),
    ]


class TestPurefbLagAbsent:
    """state=absent reports ok for a LAG that is not, or cannot be, there."""

    def test_module_runs_with_the_name_helpers_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        helper = "absent_unless_one_object_name"
        assert getattr(sys.modules[MOD], helper) is getattr(real_common, helper)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("name,reason", NO_OBJECT_NAMES)
    def test_name_of_no_object_ends_the_removal_unchanged(
        self, name, reason, check_mode
    ):
        """Every LAG such a name could reach exists, and none is deleted."""
        module = _module(check_mode=check_mode, name=name, state="absent")
        blade = _blade(lags=_three_lags())
        run = _run(module, blade)
        assert _result(module) == {"changed": False}
        module.warn.assert_called_once_with(ABSENT_WARNING.format(name, reason))
        run.get_system.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("name", ["lag*", "*", "lag2,"])
    def test_name_the_array_would_answer_with_one_lag_removes_nothing(
        self, name, check_mode
    ):
        """An array that reads the name as a pattern or a list finds lag2."""
        module = _module(check_mode=check_mode, name=name, state="absent")
        blade = _blade(
            lags=_three_lags(), named_read=_valid([_lag("lag2", ["CH1.ETH5"])])
        )
        _run(module, blade)
        assert _result(module) == {"changed": False}
        module.warn.assert_called_once()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("name", ["lag2,lag3", "lag2,"])
    def test_only_a_removing_task_is_settled_by_its_name(self, name):
        """A task that creates or changes still refuses a list of names."""
        module = _module(check_mode=True, name=name, ports=["CH1.ETH5"])
        blade = _blade(lags=_three_lags())
        _run(module, blade)
        assert _failure(module) == ONE_NAME.format(name)
        module.warn.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("name", ["lag9", " lag9 ", "LAG2"])
    def test_missing_lag_is_unchanged_without_a_warning(self, name, check_mode):
        module = _module(check_mode=check_mode, name=name, state="absent")
        blade = _blade(lags=_three_lags())
        _run(module, blade)
        assert _result(module) == {"changed": False}
        module.warn.assert_not_called()
        blade.get_link_aggregation_groups.assert_called_once_with(names=[name])
        _no_write(blade)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "ports", [[], [""], ["bogus"], ["CH1.ETH1"], ["CH1.ETH5,CH1.ETH6"]]
    )
    def test_ports_are_not_judged_for_a_removal(self, ports, check_mode):
        """A removal names no port: whatever is given, the LAG is deleted."""
        module = _module(
            check_mode=check_mode, name="lag2", state="absent", ports=ports
        )
        blade = _blade(lags=_three_lags())
        _run(module, blade)
        assert _result(module) == {"changed": True}
        if check_mode:
            _no_write(blade)
        else:
            blade.delete_link_aggregation_groups.assert_called_once_with(names=["lag2"])
            blade.post_link_aggregation_groups.assert_not_called()
            blade.patch_link_aggregation_groups.assert_not_called()

    @pytest.mark.parametrize("name", [" LAG2 ", "Lag2", "lag2"])
    def test_delete_names_the_lag_as_it_is_stored(self, name):
        """A LAG the array returns for the name in another letter case, or
        with white space around it, is the LAG of the task."""
        module = _module(name=name, state="absent")
        blade = _blade(
            lags=_three_lags(), named_read=_valid([_lag("lag2", ["CH1.ETH5"])])
        )
        _run(module, blade)
        blade.delete_link_aggregation_groups.assert_called_once_with(names=["lag2"])
        assert _result(module) == {"changed": True}

    @pytest.mark.parametrize("returned", ["lag3", "lag20", "lag"])
    def test_lag_returned_under_another_name_is_addressed_as_the_task_names_it(
        self, returned
    ):
        """Only the letter case of a name and the white space around it are
        the array's to settle: a LAG it returns under any other name is not
        deleted under that name."""
        module = _module(name="lag2", state="absent")
        blade = _blade(
            lags=_three_lags(), named_read=_valid([_lag(returned, ["CH1.ETH6"])])
        )
        _run(module, blade)
        blade.delete_link_aggregation_groups.assert_called_once_with(names=["lag2"])
        assert _result(module) == {"changed": True}

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_answer_with_several_lags_deletes_none(self, check_mode):
        """Nothing in the task says which of the LAGs returned it names."""
        module = _module(check_mode=check_mode, name="lag2", state="absent")
        blade = _blade(
            lags=_three_lags(),
            named_read=_valid([_lag("lag2", ["CH1.ETH5"]), _lag("lag3", ["CH1.ETH6"])]),
        )
        _run(module, blade)
        assert _failure(module) == (
            "LAG lag2 was not deleted: the array answered the name with 2 "
            "Link Aggregation Groups."
        )
        _no_write(blade)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("name", ["uplink", " uplink ", "Uplink"])
    def test_preconfigured_lag_still_fails(self, name, check_mode):
        """The refusal for the built-in LAG is kept, whatever the spelling."""
        module = _module(check_mode=check_mode, name=name, state="absent")
        blade = _blade(named_read=_valid([_lag("uplink", UPLINK_PORTS)]))
        _run(module, blade)
        assert _failure(module) == PRECONFIGURED
        _no_write(blade)
