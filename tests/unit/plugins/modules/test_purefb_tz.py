# Copyright: (c) 2026, Everpure Ansible Team <pure-ansible-team@everpuredata.com>
# GNU General Public License v3.0+ (see COPYING.GPLv3 or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Unit tests for purefb_tz module."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import importlib
import sys
import multiprocessing
import ctypes
from unittest.mock import Mock, call, patch, MagicMock

import pytest
from ansible.module_utils.compat.version import LooseVersion as RealLooseVersion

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

from plugins.modules.purefb_tz import (
    main,
    set_timezone,
    _context_kwargs,
    GET_CONTEXT_API_VERSION,
    PATCH_CONTEXT_API_VERSION,
)

MODULE = "plugins.modules.purefb_tz"
MEMBER = "fb-member-01"
CURRENT_TZ = "America/Los_Angeles"
# What the array answers when the context names no array of its fleet.
NOT_IN_FLEET = "Cannot find array in fleet"
NOT_PERMITTED = "Operation not permitted."


def _module(timezone=CURRENT_TZ, context="", check_mode=False):
    module = Mock()
    module.params = {"timezone": timezone, "context": context}
    module.check_mode = check_mode
    module.exit_json = Mock(side_effect=SystemExit)
    module.fail_json = Mock(side_effect=SystemExit)
    return module


@pytest.fixture(autouse=True)
def fleet_message_of_the_collection():
    """Give the module the function that words a context outside the fleet.

    The module imports it from module_utils, which this file replaces with a
    stand-in. The function itself needs no client.
    """
    common = importlib.import_module("plugins.module_utils.common")
    with patch(
        MODULE + ".context_not_in_fleet", common.context_not_in_fleet, create=True
    ):
        yield


def _refused(message, status_code=400):
    """A refused request in the shape the SDK returns it"""
    error = Mock(spec=["message"])
    error.message = message
    response = Mock(spec=["status_code", "errors"])
    response.status_code = status_code
    response.errors = [error]
    return response


def _message(response, default="Unknown error"):
    """Stand-in for get_error_message, which lives in the mocked module_utils"""
    errors = getattr(response, "errors", None)
    return errors[0].message if errors else default


def _blade(current_tz=CURRENT_TZ, get_status=200, patch_status=200, zones=None):
    """A client whose array has the time zone given. zones gives the time
    zone of each array that a context resolves to, one or several"""
    blade = Mock()
    if get_status != 200:
        get_res = _refused(NOT_PERMITTED, get_status)
    else:
        get_res = Mock()
        get_res.status_code = get_status
        get_res.items = []
        for zone in [current_tz] if zones is None else zones:
            array = Mock()
            array.time_zone = zone
            get_res.items.append(array)
    blade.get_arrays.return_value = get_res
    patch_res = Mock()
    patch_res.status_code = patch_status
    blade.patch_arrays.return_value = patch_res
    return blade


def _run(func, *args):
    try:
        func(*args)
    except SystemExit:
        pass


@patch(MODULE + ".LooseVersion", RealLooseVersion)
class TestContextKwargs:
    """_context_kwargs adds context_names only when set and the gate is met"""

    def test_empty_without_context(self):
        module = Mock()
        module.params = {"context": ""}
        assert _context_kwargs(module, "2.30", PATCH_CONTEXT_API_VERSION) == {}

    def test_patch_gate_met(self):
        module = Mock()
        module.params = {"context": MEMBER}
        assert _context_kwargs(module, "2.30", PATCH_CONTEXT_API_VERSION) == {
            "context_names": [MEMBER]
        }

    def test_patch_gate_not_met(self):
        module = Mock()
        module.params = {"context": MEMBER}
        assert _context_kwargs(module, "2.29", PATCH_CONTEXT_API_VERSION) == {}

    def test_get_gate_met(self):
        module = Mock()
        module.params = {"context": MEMBER}
        assert _context_kwargs(module, "2.22", GET_CONTEXT_API_VERSION) == {
            "context_names": [MEMBER]
        }

    def test_get_gate_not_met(self):
        module = Mock()
        module.params = {"context": MEMBER}
        assert _context_kwargs(module, "2.21", GET_CONTEXT_API_VERSION) == {}


@patch(MODULE + ".LooseVersion", RealLooseVersion)
@patch(MODULE + ".flashblade")
class TestSetTimezone:
    """set_timezone builds the PATCH with or without context"""

    def test_set_without_context(self, mock_fb):
        module = _module(timezone="UTC")
        blade = _blade()

        _run(set_timezone, module, blade, "2.30")

        mock_fb.Array.assert_called_once_with(time_zone="UTC")
        blade.patch_arrays.assert_called_once_with(mock_fb.Array.return_value)
        module.exit_json.assert_called_once_with(changed=True)
        module.fail_json.assert_not_called()

    def test_set_with_context(self, mock_fb):
        module = _module(timezone="UTC", context=MEMBER)
        blade = _blade()

        _run(set_timezone, module, blade, "2.30")

        mock_fb.Array.assert_called_once_with(time_zone="UTC")
        blade.patch_arrays.assert_called_once_with(
            mock_fb.Array.return_value, context_names=[MEMBER]
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_check_mode_does_not_patch(self, mock_fb):
        module = _module(timezone="UTC", context=MEMBER, check_mode=True)
        blade = _blade()

        _run(set_timezone, module, blade, "2.30")

        blade.patch_arrays.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    def test_api_error_fails(self, mock_fb):
        module = _module(timezone="UTC")
        blade = _blade(patch_status=400)

        _run(set_timezone, module, blade, "2.30")

        module.fail_json.assert_called_once()
        assert "Failed to set timezone" in module.fail_json.call_args[1]["msg"]
        module.exit_json.assert_not_called()


@patch(MODULE + ".LooseVersion", RealLooseVersion)
@patch(MODULE + ".flashblade")
@patch(MODULE + ".get_rest_api_version")
@patch(MODULE + ".get_system")
@patch(MODULE + ".AnsibleModule")
@patch(MODULE + ".HAS_PYTZ", True)
@patch(MODULE + ".HAS_PYPURECLIENT", True)
class TestMain:
    """main wires the context into both calls and gates it"""

    def test_unchanged_without_context(
        self, mock_ansible_module, mock_get_system, mock_version, mock_fb
    ):
        module = _module()
        mock_ansible_module.return_value = module
        blade = _blade()
        mock_get_system.return_value = blade
        mock_version.return_value = "2.30"

        _run(main)

        blade.get_arrays.assert_called_once_with()
        blade.patch_arrays.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_unchanged_with_context(
        self, mock_ansible_module, mock_get_system, mock_version, mock_fb
    ):
        module = _module(context=MEMBER)
        mock_ansible_module.return_value = module
        blade = _blade()
        mock_get_system.return_value = blade
        mock_version.return_value = "2.30"

        _run(main)

        blade.get_arrays.assert_called_once_with(context_names=[MEMBER])
        blade.patch_arrays.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_change_with_context(
        self, mock_ansible_module, mock_get_system, mock_version, mock_fb
    ):
        module = _module(timezone="UTC", context=MEMBER)
        mock_ansible_module.return_value = module
        blade = _blade()
        mock_get_system.return_value = blade
        mock_version.return_value = "2.30"

        _run(main)

        blade.get_arrays.assert_called_once_with(context_names=[MEMBER])
        mock_fb.Array.assert_called_once_with(time_zone="UTC")
        blade.patch_arrays.assert_called_once_with(
            mock_fb.Array.return_value, context_names=[MEMBER]
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_change_without_context_on_old_array(
        self, mock_ansible_module, mock_get_system, mock_version, mock_fb
    ):
        module = _module(timezone="UTC")
        mock_ansible_module.return_value = module
        blade = _blade()
        mock_get_system.return_value = blade
        mock_version.return_value = "2.21"

        _run(main)

        blade.get_arrays.assert_called_once_with()
        blade.patch_arrays.assert_called_once_with(mock_fb.Array.return_value)
        module.exit_json.assert_called_once_with(changed=True)
        module.fail_json.assert_not_called()

    def test_context_below_patch_gate_fails_before_any_call(
        self, mock_ansible_module, mock_get_system, mock_version, mock_fb
    ):
        module = _module(timezone="UTC", context=MEMBER)
        mock_ansible_module.return_value = module
        blade = _blade()
        mock_get_system.return_value = blade
        mock_version.return_value = "2.29"

        _run(main)

        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "context requires FlashBlade REST version 2.30" in msg
        assert "2.29" in msg
        blade.get_arrays.assert_not_called()
        blade.patch_arrays.assert_not_called()
        module.exit_json.assert_not_called()

    def test_context_at_get_gate_only_still_fails(
        self, mock_ansible_module, mock_get_system, mock_version, mock_fb
    ):
        """A 2.22 array can read with context but cannot write with it"""
        module = _module(context=MEMBER, check_mode=True)
        mock_ansible_module.return_value = module
        blade = _blade()
        mock_get_system.return_value = blade
        mock_version.return_value = "2.22"

        _run(main)

        module.fail_json.assert_called_once()
        blade.get_arrays.assert_not_called()
        blade.patch_arrays.assert_not_called()

    def test_get_arrays_error_fails(
        self, mock_ansible_module, mock_get_system, mock_version, mock_fb
    ):
        module = _module(context="not-a-member")
        mock_ansible_module.return_value = module
        blade = _blade(get_status=400)
        mock_get_system.return_value = blade
        mock_version.return_value = "2.30"

        _run(main)

        module.fail_json.assert_called_once()
        assert "Failed to get array settings" in module.fail_json.call_args[1]["msg"]
        blade.patch_arrays.assert_not_called()

    def test_check_mode_change_with_context(
        self, mock_ansible_module, mock_get_system, mock_version, mock_fb
    ):
        module = _module(timezone="UTC", context=MEMBER, check_mode=True)
        mock_ansible_module.return_value = module
        blade = _blade()
        mock_get_system.return_value = blade
        mock_version.return_value = "2.30"

        _run(main)

        blade.get_arrays.assert_called_once_with(context_names=[MEMBER])
        blade.patch_arrays.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    @patch(MODULE + ".pytz", create=True)
    @patch(MODULE + "._get_local_tz")
    def test_local_timezone_fallback(
        self,
        mock_local_tz,
        mock_pytz,
        mock_ansible_module,
        mock_get_system,
        mock_version,
        mock_fb,
    ):
        module = _module(timezone=None)
        mock_ansible_module.return_value = module
        blade = _blade()
        mock_get_system.return_value = blade
        mock_version.return_value = "2.30"
        mock_local_tz.return_value = "Europe/London"
        mock_pytz.all_timezones_set = {"Europe/London", "UTC"}

        _run(main)

        mock_local_tz.assert_called_once_with(module)
        mock_fb.Array.assert_called_once_with(time_zone="Europe/London")
        blade.patch_arrays.assert_called_once_with(mock_fb.Array.return_value)
        module.exit_json.assert_called_once_with(changed=True)

    @patch(MODULE + ".pytz", create=True)
    @patch(MODULE + "._get_local_tz")
    def test_invalid_local_timezone_fails(
        self,
        mock_local_tz,
        mock_pytz,
        mock_ansible_module,
        mock_get_system,
        mock_version,
        mock_fb,
    ):
        module = _module(timezone=None)
        mock_ansible_module.return_value = module
        blade = _blade()
        mock_get_system.return_value = blade
        mock_version.return_value = "2.30"
        mock_local_tz.return_value = "Nowhere/Land"
        mock_pytz.all_timezones_set = {"UTC"}

        _run(main)

        module.fail_json.assert_called_once()
        assert "is not valid" in module.fail_json.call_args[1]["msg"]
        blade.get_arrays.assert_not_called()
        blade.patch_arrays.assert_not_called()


def _run_main(module, blade, api_version="2.30"):
    """Run main() against the client; return the Array model, whose calls
    show what a PATCH carries"""
    with patch(MODULE + ".AnsibleModule", return_value=module), patch(
        MODULE + ".get_system", return_value=blade
    ), patch(MODULE + ".get_rest_api_version", return_value=api_version), patch(
        MODULE + ".LooseVersion", RealLooseVersion
    ), patch(
        MODULE + ".get_error_message", side_effect=_message
    ), patch(
        MODULE + ".HAS_PYTZ", True
    ), patch(
        MODULE + ".HAS_PYPURECLIENT", True
    ), patch(
        MODULE + ".flashblade"
    ) as sdk:
        _run(main)
    return sdk.Array


class TestContextOfOneArray:
    """The time zone is read from, and set on, the one array the context
    names: with several arrays the first would decide for the others"""

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("context", ["fb-member-01,fb-member-02", "fleet1"])
    @pytest.mark.parametrize(
        "zones",
        [
            [CURRENT_TZ, "UTC"],
            ["UTC", CURRENT_TZ],
            [CURRENT_TZ, CURRENT_TZ],
            ["UTC", "UTC", "UTC"],
            [],
        ],
    )
    def test_context_of_several_arrays_or_none_fails(self, zones, context, check_mode):
        module = _module(context=context, check_mode=check_mode)
        blade = _blade(zones=zones)

        _run_main(module, blade)

        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg="Context {0} matched {1} arrays. The context must name a single "
            "fleet member.".format(context, len(zones))
        )
        assert blade.mock_calls == [call.get_arrays(context_names=[context])]

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("context", ["", MEMBER])
    @pytest.mark.parametrize("zone, changed", [(CURRENT_TZ, False), ("UTC", True)])
    def test_one_array_is_read_and_set_as_before(
        self, zone, changed, context, check_mode
    ):
        module = _module(timezone=zone, context=context, check_mode=check_mode)
        blade = _blade()

        array_model = _run_main(module, blade)

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=changed)
        ctx = {"context_names": [context]} if context else {}
        requests = [call.get_arrays(**ctx)]
        if changed and not check_mode:
            array_model.assert_called_once_with(time_zone=zone)
            requests.append(call.patch_arrays(array_model.return_value, **ctx))
        assert blade.mock_calls == requests


class TestContextOutsideTheFleet:
    """A context that names no array of the fleet is reported as that"""

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("zone", [CURRENT_TZ, "UTC"])
    def test_array_that_is_not_in_the_fleet_is_named(self, zone, check_mode):
        module = _module(timezone=zone, context=MEMBER, check_mode=check_mode)
        blade = _blade()
        blade.get_arrays.return_value = _refused(NOT_IN_FLEET)

        _run_main(module, blade)

        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg="Array {0} named in context is not in the fleet. Error: {1}".format(
                MEMBER, NOT_IN_FLEET
            )
        )
        assert blade.mock_calls == [call.get_arrays(context_names=[MEMBER])]

    @pytest.mark.parametrize(
        "context, message",
        [(MEMBER, NOT_PERMITTED), ("", NOT_PERMITTED), ("", NOT_IN_FLEET)],
    )
    def test_any_other_refused_read_is_reported_as_before(self, context, message):
        module = _module(timezone="UTC", context=context)
        blade = _blade()
        blade.get_arrays.return_value = _refused(message)

        _run_main(module, blade)

        module.fail_json.assert_called_once_with(
            msg="Failed to get array settings. Error: " + message
        )
        blade.patch_arrays.assert_not_called()


class TestMainDependencies:
    """main fails before contacting the array when a dependency is missing"""

    @patch(MODULE + ".get_system")
    @patch(MODULE + ".AnsibleModule")
    @patch(MODULE + ".HAS_PYTZ", True)
    @patch(MODULE + ".HAS_PYPURECLIENT", False)
    def test_missing_sdk(self, mock_ansible_module, mock_get_system):
        module = _module()
        mock_ansible_module.return_value = module

        _run(main)

        module.fail_json.assert_called_once()
        assert "py-pure-client sdk is required" in module.fail_json.call_args[1]["msg"]
        mock_get_system.assert_not_called()

    @patch(MODULE + ".get_system")
    @patch(MODULE + ".AnsibleModule")
    @patch(MODULE + ".HAS_PYTZ", False)
    @patch(MODULE + ".HAS_PYPURECLIENT", True)
    def test_missing_pytz(self, mock_ansible_module, mock_get_system):
        module = _module()
        mock_ansible_module.return_value = module

        _run(main)

        module.fail_json.assert_called_once()
        assert "pytz is required" in module.fail_json.call_args[1]["msg"]
        mock_get_system.assert_not_called()
