# Copyright: (c) 2026, Pure Storage Ansible Team <pure-ansible-team@everpuredata.com>
# GNU General Public License v3.0+ (see COPYING.GPLv3 or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Unit tests for the purefb_connect module."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import re
import sys
import multiprocessing
import ctypes
from unittest.mock import Mock, call, patch, MagicMock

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
sys.modules[
    "ansible_collections.everpure.flashblade.plugins.module_utils.time_utils"
] = MagicMock()

import pytest
from ansible.module_utils.compat.version import LooseVersion

from plugins.modules.purefb_connect import (
    _check_connected,
    break_connection,
    create_connection,
    main,
    update_connection,
)

# The window times are checked with the collection's own conversion and the
# error it raises, not with the module_utils mocks.
from plugins.module_utils.time_utils import (
    TimeConversionError as RealTimeConversionError,
    time_to_milliseconds as real_time_to_milliseconds,
)

# What the module says about a fleet context is the collection's own text.
from plugins.module_utils.common import (
    context_not_in_fleet as real_context_not_in_fleet,
)

MOD = "plugins.modules.purefb_connect"
LOCAL_NAME = "local-array"
REMOTE_NAME = "peer-array"
REMOTE_URL = "10.0.0.2"
REMOTE_TOKEN = "remote-token"
REFUSAL = "Operation not permitted."
TIMES = {"12AM": 0, "1AM": 3600000, "7AM": 25200000}


def _ok(items=(), total=None):
    """A response that answered 200. The items come as an iterator, like the
    SDK's ItemIterator: it cannot be indexed, only iterated."""
    res = Mock(spec=["status_code", "items", "total_item_count"])
    res.status_code = 200
    res.items = iter(list(items))
    res.total_item_count = len(items) if total is None else total
    return res


def _refused(message=REFUSAL, status_code=400):
    """A response the array refused: it carries errors and neither items nor
    a count."""
    error = Mock(spec=["message"])
    error.message = message
    res = Mock(spec=["status_code", "errors"])
    res.status_code = status_code
    res.errors = [error]
    return res


def _error_message(response, default="Unknown error"):
    """What get_error_message of module_utils returns."""
    errors = getattr(response, "errors", None)
    return errors[0].message if errors else default


def _writes(client):
    """Names of the calls made on a client that are not reads."""
    return [call[0] for call in client.method_calls if not call[0].startswith("get_")]


def _module(check_mode=False, **overrides):
    module = Mock()
    module.params = {
        "state": "present",
        "encrypted": False,
        "target_url": REMOTE_URL,
        "target_api": REMOTE_TOKEN,
        "target_repl": None,
        "default_limit": None,
        "window_limit": None,
        "window_start": None,
        "window_end": None,
        "context": "",
    }
    module.params.update(overrides)
    module.check_mode = check_mode
    module.exit_json = Mock(side_effect=SystemExit)
    module.fail_json = Mock(side_effect=SystemExit)
    return module


def _failure(module):
    """The message of the one fail_json call."""
    module.fail_json.assert_called_once()
    return module.fail_json.call_args[1]["msg"]


def _blade(connections=(), total=None):
    """The local array. Every read answers 200 with a fresh iterator."""
    local = Mock(spec=["name"])
    local.name = LOCAL_NAME
    blade = Mock()
    blade.get_arrays.side_effect = lambda **kwargs: _ok([local])
    blade.get_fleets.side_effect = lambda **kwargs: _ok([])
    blade.get_array_connections.side_effect = lambda **kwargs: _ok(connections, total)
    blade.get_file_system_replica_links.side_effect = lambda **kwargs: _ok()
    blade.get_bucket_replica_links.side_effect = lambda **kwargs: _ok()
    blade.post_array_connections.return_value = _ok()
    blade.patch_array_connections.return_value = _ok()
    blade.delete_array_connections.return_value = _ok()
    return blade


def _by_remote_name(connections):
    """A read of the array connections that honours a filter on the name of
    the remote array, as the array does."""

    def read(**kwargs):
        found = list(connections)
        if kwargs.get("filter"):
            name = kwargs["filter"].split("'")[1]
            found = [item for item in found if item.remote.name == name]
        return _ok(found)

    return read


def _remote(connections=0):
    """The array at target_url, holding a number of array connections."""
    array = Mock(spec=["name"])
    array.name = REMOTE_NAME
    key = Mock(spec=["connection_key"])
    key.connection_key = "key-1"
    remote = Mock()
    remote.get_arrays.side_effect = lambda **kwargs: _ok([array])
    remote.get_array_connections.side_effect = lambda **kwargs: _ok(total=connections)
    remote.post_array_connections_connection_key.side_effect = lambda **kwargs: _ok(
        [key]
    )
    return remote


def _target(management_address=REMOTE_URL, status="connected"):
    """An array connection without bandwidth limits, as the array lists it.
    Only the array that formed the connection holds the management address."""
    target = Mock(
        spec=[
            "management_address",
            "remote",
            "status",
            "encrypted",
            "replication_addresses",
            "throttle",
        ]
    )
    target.management_address = management_address
    target.remote = Mock(spec=["name"])
    target.remote.name = REMOTE_NAME
    target.status = status
    target.encrypted = False
    target.replication_addresses = ["10.0.1.2"]
    target.throttle = Mock(spec=["default_limit", "window_limit", "window"])
    target.throttle.default_limit = None
    target.throttle.window_limit = None
    target.throttle.window = Mock(spec=["start", "end"])
    target.throttle.window.start = None
    target.throttle.window.end = None
    return target


class _Model(dict):
    """Stand-in for an SDK model. It compares like the dict of its fields,
    and like the SDK models it leaves a field that is None out of a request."""

    def __init__(self, **fields):
        super().__init__(fields)

    def as_request_dict(self):
        return dict(
            (
                key,
                value.as_request_dict() if isinstance(value, _Model) else value,
            )
            for key, value in self.items()
            if value is not None
        )


def _sent(body):
    """The JSON object the SDK sends for a request body: a model is sent
    without the fields that are None, a plain dict is sent as it is, with a
    None as an explicit null."""
    if isinstance(body, _Model):
        body = body.as_request_dict()
    if isinstance(body, dict):
        return dict((key, _sent(value)) for key, value in body.items())
    return body


def _patched(blade):
    """The JSON body of the one update sent to the array."""
    blade.patch_array_connections.assert_called_once()
    return _sent(blade.patch_array_connections.call_args[1]["array_connection"])


def _posted(blade):
    """The JSON body of the one connection request sent to the array."""
    blade.post_array_connections.assert_called_once()
    return _sent(blade.post_array_connections.call_args[1]["array_connection"])


@pytest.fixture(autouse=True)
def _sdk():
    """Request bodies become dict-like stand-ins so that they can be compared."""
    with patch(MOD + ".LooseVersion", LooseVersion), patch(
        MOD + ".get_rest_api_version", return_value="2.30"
    ), patch(MOD + ".get_error_message", _error_message), patch(
        MOD + ".context_not_in_fleet", real_context_not_in_fleet, create=True
    ), patch(
        MOD + ".ArrayConnectionPost", _Model
    ), patch(
        MOD + ".Throttle", _Model
    ), patch(
        MOD + ".TimeWindow", _Model
    ), patch(
        MOD + ".time_to_milliseconds", TIMES.__getitem__
    ):
        yield


@pytest.fixture
def client():
    """The SDK client factory the module logs in to the remote array with."""
    with patch(MOD + ".Client") as factory:
        yield factory


@pytest.fixture
def clock():
    """The real conversion of the window times, with the error it raises."""
    with patch(MOD + ".time_to_milliseconds", real_time_to_milliseconds), patch(
        MOD + ".TimeConversionError", RealTimeConversionError, create=True
    ):
        yield


class TestBreakConnection:
    @patch("plugins.modules.purefb_connect.LooseVersion", LooseVersion)
    @patch("plugins.modules.purefb_connect.get_rest_api_version", return_value="2.21")
    def test_disconnect_iterates_the_arrays_response(self, _version):
        """Regression: get_arrays().items was indexed with [0], which raises
        TypeError on the SDK iterator and made every disconnect crash."""
        module = _module()
        blade = _blade()

        with pytest.raises(SystemExit):
            break_connection(module, blade, _target())

        blade.delete_array_connections.assert_called_once_with(
            remote_names=["peer-array"]
        )
        module.exit_json.assert_called_once_with(changed=True)
        module.fail_json.assert_not_called()

    @patch("plugins.modules.purefb_connect.LooseVersion", LooseVersion)
    @patch("plugins.modules.purefb_connect.get_rest_api_version", return_value="2.21")
    def test_disconnect_check_mode_changes_nothing(self, _version):
        module = _module(check_mode=True)
        blade = _blade()

        with pytest.raises(SystemExit):
            break_connection(module, blade, _target())

        blade.delete_array_connections.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    @patch("plugins.modules.purefb_connect.LooseVersion", LooseVersion)
    @patch("plugins.modules.purefb_connect.get_rest_api_version", return_value="2.21")
    def test_disconnect_refused_from_the_target_side(self, _version):
        """Only the array that formed the connection holds the management
        address; the other side must fail cleanly rather than call delete."""
        module = _module()
        blade = _blade()
        target = _target()
        target.management_address = None

        with pytest.raises(SystemExit):
            break_connection(module, blade, target)

        module.fail_json.assert_called_once()
        blade.delete_array_connections.assert_not_called()

    def test_check_mode_refuses_the_target_side_like_the_real_run(self):
        """Check mode must not promise a disconnect the real run refuses."""
        module = _module(check_mode=True)
        blade = _blade()

        with pytest.raises(SystemExit):
            break_connection(module, blade, _target(management_address=None))

        assert "array that formed the connection" in _failure(module)
        module.exit_json.assert_not_called()
        assert blade.method_calls == []

    def test_refused_read_of_the_array_name_is_reported(self):
        module = _module()
        blade = _blade()
        blade.get_arrays.side_effect = lambda **kwargs: _refused()

        with pytest.raises(SystemExit):
            break_connection(module, blade, _target())

        assert _failure(module) == (
            "Failed to read the array name. Error: Operation not permitted."
        )
        blade.delete_array_connections.assert_not_called()

    def test_check_mode_reports_a_refused_read_like_the_real_run(self):
        """The real run stops at a refused read of the array name, so check
        mode makes the same read and must not promise the disconnect."""
        module = _module(check_mode=True)
        blade = _blade()
        blade.get_arrays.side_effect = lambda **kwargs: _refused()

        with pytest.raises(SystemExit):
            break_connection(module, blade, _target())

        assert _failure(module) == (
            "Failed to read the array name. Error: Operation not permitted."
        )
        module.exit_json.assert_not_called()
        assert _writes(blade) == []

    def test_refused_disconnect_is_reported(self):
        module = _module()
        blade = _blade()
        blade.delete_array_connections.return_value = _refused()

        with pytest.raises(SystemExit):
            break_connection(module, blade, _target())

        assert _failure(module) == (
            "Failed to disconnect peer-array from local-array. "
            "Error: Operation not permitted."
        )

    def test_context_is_sent_with_the_local_requests(self):
        module = _module(context="fleet-member")
        blade = _blade()

        with pytest.raises(SystemExit):
            break_connection(module, blade, _target())

        blade.get_arrays.assert_called_once_with(context_names=["fleet-member"])
        blade.delete_array_connections.assert_called_once_with(
            remote_names=["peer-array"], context_names=["fleet-member"]
        )


class TestCheckConnected:
    def test_refused_read_is_reported(self, client):
        module = _module()
        blade = _blade()
        blade.get_array_connections.side_effect = lambda **kwargs: _refused()

        with pytest.raises(SystemExit):
            _check_connected(module, blade)

        assert _failure(module) == (
            "Failed to read the array connections. Error: Operation not permitted."
        )
        client.assert_not_called()

    def test_connection_formed_here_is_found_by_its_address(self, client):
        target = _target()

        assert _check_connected(_module(), _blade([target])) is target
        client.assert_not_called()

    @pytest.mark.parametrize(
        "status", ["connected", "connecting", "partially_connected"]
    )
    def test_connection_that_is_not_fully_up_is_found(self, client, status):
        target = _target(status=status)

        assert _check_connected(_module(), _blade([target])) is target
        client.assert_not_called()

    def test_incompatible_connection_is_found(self, client):
        """A connection exists whatever its status: one the array reports as
        incompatible is still the connection to that address."""
        target = _target(status="incompatible")

        assert _check_connected(_module(), _blade([target])) is target
        client.assert_not_called()

    def test_connection_listed_without_a_status_is_found(self, client):
        """The address decides, not the status, so a connection that is
        listed without one is the connection to that address too."""
        target = _target(status=None)

        assert _check_connected(_module(), _blade([target])) is target
        client.assert_not_called()

    def test_first_connection_at_the_address_is_returned(self, client):
        """Two connections that hold the same management address are matched
        in the order the array lists them, whatever their status."""
        first = _target(status="incompatible")
        first.remote.name = "old-array"
        second = _target()

        assert _check_connected(_module(), _blade([first, second])) is first
        assert _check_connected(_module(), _blade([second, first])) is second
        client.assert_not_called()

    def test_another_address_is_not_connected(self, client):
        module = _module(state="absent", target_url="192.0.2.1", target_api=None)

        assert _check_connected(module, _blade([_target()])) is None
        client.assert_not_called()

    def test_another_address_is_not_connected_whatever_the_status(self, client):
        module = _module(state="absent", target_url="192.0.2.1", target_api=None)
        blade = _blade([_target(status="incompatible")])

        assert _check_connected(module, blade) is None
        client.assert_not_called()

    def test_context_is_sent_with_the_read(self, client):
        blade = _blade()

        assert _check_connected(_module(context="fleet-member"), blade) is None
        blade.get_array_connections.assert_called_once_with(
            context_names=["fleet-member"]
        )

    def test_connection_formed_by_the_remote_is_found_by_its_name(self, client):
        """Such a connection has no management address here, so the name of
        the array at target_url decides."""
        target = _target(management_address=None)
        remote = client.return_value = _remote()

        assert _check_connected(_module(), _blade([target])) is target
        client.assert_called_once_with(target=REMOTE_URL, api_token=REMOTE_TOKEN)
        assert _writes(remote) == []

    def test_remote_login_failure_is_reported(self, client):
        module = _module()
        client.side_effect = Exception("no route to host")

        with pytest.raises(SystemExit):
            _check_connected(module, _blade([_target(management_address=None)]))

        assert _failure(module) == (
            "Failed to connect to remote array 10.0.0.2. Error: no route to host"
        )

    def test_refused_read_of_the_remote_name_is_reported(self, client):
        module = _module()
        remote = client.return_value = _remote()
        remote.get_arrays.side_effect = lambda **kwargs: _refused()

        with pytest.raises(SystemExit):
            _check_connected(module, _blade([_target(management_address=None)]))

        assert _failure(module) == (
            "Failed to read the array name from 10.0.0.2. "
            "Error: Operation not permitted."
        )

    def test_connection_formed_by_the_remote_needs_target_api(self, client):
        """Without a token the array at target_url cannot be asked its name:
        the failure names the option, and no login is tried."""
        module = _module(state="absent", target_api=None)

        with pytest.raises(SystemExit):
            _check_connected(module, _blade([_target(management_address=None)]))

        assert _failure(module) == (
            "target_api is required to identify a connection that was "
            "formed by the remote array"
        )
        client.assert_not_called()


class TestCreateConnection:
    def test_check_mode_creates_no_connection_key(self, client):
        """The connection key is an object on the remote array: check mode
        reads both arrays and sends nothing to either."""
        module = _module(check_mode=True)
        blade = _blade()
        remote = client.return_value = _remote()

        with pytest.raises(SystemExit):
            create_connection(module, blade)

        remote.post_array_connections_connection_key.assert_not_called()
        assert _writes(remote) == []
        assert _writes(blade) == []
        module.exit_json.assert_called_once_with(changed=True)
        module.fail_json.assert_not_called()

    def test_create_requests_the_key_and_connects(self, client):
        module = _module()
        blade = _blade()
        remote = client.return_value = _remote()

        with pytest.raises(SystemExit):
            create_connection(module, blade)

        client.assert_called_once_with(target=REMOTE_URL, api_token=REMOTE_TOKEN)
        remote.post_array_connections_connection_key.assert_called_once_with()
        blade.post_array_connections.assert_called_once_with(
            array_connection={
                "management_address": REMOTE_URL,
                "replication_addresses": None,
                "encrypted": False,
                "connection_key": "key-1",
            }
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_create_with_bandwidth_limits(self, client):
        module = _module(
            encrypted=True,
            target_repl=["10.0.1.2"],
            default_limit="5M",
            window_limit="28G",
            window_start="1AM",
            window_end="7AM",
        )
        blade = _blade()
        client.return_value = _remote()

        with pytest.raises(SystemExit):
            create_connection(module, blade)

        blade.post_array_connections.assert_called_once_with(
            array_connection={
                "management_address": REMOTE_URL,
                "replication_addresses": ["10.0.1.2"],
                "encrypted": True,
                "connection_key": "key-1",
                "throttle": {
                    "default_limit": 5242880,
                    "window_limit": 30064771072,
                    "window": {"start": 3600000, "end": 25200000},
                },
            }
        )

    def test_limits_are_worked_out_before_the_key_is_requested(self, client):
        """A value that cannot be converted must not leave a key behind."""
        module = _module(window_limit="28G")
        blade = _blade()
        remote = client.return_value = _remote()

        def _to_milliseconds(value):
            assert not remote.post_array_connections_connection_key.called
            return TIMES[value]

        with patch(MOD + ".time_to_milliseconds", _to_milliseconds):
            with pytest.raises(SystemExit):
                create_connection(module, blade)

        remote.post_array_connections_connection_key.assert_called_once_with()
        blade.post_array_connections.assert_called_once_with(
            array_connection={
                "management_address": REMOTE_URL,
                "replication_addresses": None,
                "encrypted": False,
                "connection_key": "key-1",
                "throttle": {
                    "window_limit": 30064771072,
                    "window": {"start": 0, "end": 0},
                },
            }
        )

    @pytest.mark.parametrize(
        "limits",
        [
            {"default_limit": "0"},
            {"window_limit": "0"},
            {"default_limit": "0B", "window_limit": "0"},
            {"window_limit": "0", "window_start": "1AM", "window_end": "7AM"},
        ],
    )
    def test_limit_of_zero_is_not_sent_with_a_new_connection(self, client, limits):
        """A new connection has no limit, and the array would keep a 0 as a
        limit of 0: nothing is sent for it."""
        module = _module(**limits)
        blade = _blade()
        client.return_value = _remote()

        with pytest.raises(SystemExit):
            create_connection(module, blade)

        assert _posted(blade) == {
            "management_address": REMOTE_URL,
            "encrypted": False,
            "connection_key": "key-1",
        }
        module.exit_json.assert_called_once_with(changed=True)

    def test_limit_of_zero_next_to_a_limit_with_a_new_connection(self, client):
        module = _module(default_limit="0", window_limit="28G", window_start="1AM")
        blade = _blade()
        client.return_value = _remote()

        with pytest.raises(SystemExit):
            create_connection(module, blade)

        assert _posted(blade)["throttle"] == {
            "window_limit": 30064771072,
            "window": {"start": 3600000, "end": 0},
        }

    def test_window_limit_of_zero_next_to_a_default_limit_with_a_new_connection(
        self, client
    ):
        module = _module(default_limit="5M", window_limit="0", window_start="1AM")
        blade = _blade()
        client.return_value = _remote()

        with pytest.raises(SystemExit):
            create_connection(module, blade)

        assert _posted(blade)["throttle"] == {"default_limit": 5242880}

    def test_context_is_sent_with_the_local_requests(self, client):
        module = _module(context="fleet-member")
        blade = _blade()
        remote = client.return_value = _remote()

        with pytest.raises(SystemExit):
            create_connection(module, blade)

        blade.get_array_connections.assert_called_once_with(
            context_names=["fleet-member"]
        )
        remote.get_array_connections.assert_called_once_with()
        assert blade.post_array_connections.call_args[1]["context_names"] == [
            "fleet-member"
        ]

    def test_fan_out_maximum_is_reported_in_check_mode(self, client):
        module = _module(check_mode=True)

        with pytest.raises(SystemExit):
            create_connection(module, _blade(total=5))

        assert _failure(module) == "FlashBlade fan-out maximum of 5 already reached"
        client.assert_not_called()

    def test_fan_in_maximum_is_reported_in_check_mode(self, client):
        module = _module(check_mode=True)
        remote = client.return_value = _remote(connections=5)

        with pytest.raises(SystemExit):
            create_connection(module, _blade())

        assert "Fan-In not supported" in _failure(module)
        assert _writes(remote) == []

    def test_refused_read_of_the_local_connections_is_reported(self, client):
        module = _module(check_mode=True)
        blade = _blade()
        blade.get_array_connections.side_effect = lambda **kwargs: _refused()

        with pytest.raises(SystemExit):
            create_connection(module, blade)

        assert _failure(module) == (
            "Failed to read the array connections. Error: Operation not permitted."
        )
        client.assert_not_called()

    def test_remote_login_failure_is_reported(self, client):
        module = _module()
        blade = _blade()
        client.side_effect = Exception("no route to host")

        with pytest.raises(SystemExit):
            create_connection(module, blade)

        assert _failure(module) == (
            "Failed to connect to remote array 10.0.0.2. Error: no route to host"
        )
        assert _writes(blade) == []

    def test_refused_read_of_the_remote_name_is_reported(self, client):
        module = _module()
        blade = _blade()
        remote = client.return_value = _remote()
        remote.get_arrays.side_effect = lambda **kwargs: _refused()

        with pytest.raises(SystemExit):
            create_connection(module, blade)

        assert _failure(module) == (
            "Failed to read the array name from 10.0.0.2. "
            "Error: Operation not permitted."
        )
        assert _writes(remote) == []
        assert _writes(blade) == []

    def test_refused_read_of_the_remote_connections_is_reported(self, client):
        module = _module()
        blade = _blade()
        remote = client.return_value = _remote()
        remote.get_array_connections.side_effect = lambda **kwargs: _refused()

        with pytest.raises(SystemExit):
            create_connection(module, blade)

        assert _failure(module) == (
            "Failed to read the array connections of remote array peer-array. "
            "Error: Operation not permitted."
        )
        assert _writes(remote) == []
        assert _writes(blade) == []

    def test_refused_connection_key_is_reported(self, client):
        module = _module()
        blade = _blade()
        remote = client.return_value = _remote()
        remote.post_array_connections_connection_key.side_effect = (
            lambda **kwargs: _refused()
        )

        with pytest.raises(SystemExit):
            create_connection(module, blade)

        assert _failure(module) == (
            "Failed to create a connection key on remote array peer-array. "
            "Error: Operation not permitted."
        )
        blade.post_array_connections.assert_not_called()

    def test_refused_connection_is_reported(self, client):
        module = _module()
        blade = _blade()
        blade.post_array_connections.return_value = _refused()
        client.return_value = _remote()

        with pytest.raises(SystemExit):
            create_connection(module, blade)

        assert _failure(module) == (
            "Failed to connect to remote array peer-array. "
            "Error: Operation not permitted."
        )


class TestUpdateConnection:
    def test_unchanged_connection_sends_nothing(self, client):
        module = _module()
        blade = _blade([_target()])
        remote = client.return_value = _remote()

        with pytest.raises(SystemExit):
            update_connection(module, blade)

        blade.get_array_connections.assert_called_once_with(
            filter="remote.name='peer-array'"
        )
        assert _writes(blade) == []
        assert _writes(remote) == []
        module.exit_json.assert_called_once_with(changed=False)

    def test_change_is_sent(self, client):
        module = _module(target_repl=["10.0.1.3"])
        blade = _blade([_target()])
        client.return_value = _remote()

        with pytest.raises(SystemExit):
            update_connection(module, blade)

        blade.patch_array_connections.assert_called_once_with(
            remote_names=["peer-array"],
            array_connection={"replication_addresses": ["10.0.1.3"]},
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_check_mode_change_sends_nothing(self, client):
        module = _module(check_mode=True, target_repl=["10.0.1.3"])
        blade = _blade([_target()])
        remote = client.return_value = _remote()

        with pytest.raises(SystemExit):
            update_connection(module, blade)

        assert _writes(blade) == []
        assert _writes(remote) == []
        module.exit_json.assert_called_once_with(changed=True)

    def test_remote_login_failure_is_reported(self, client):
        module = _module()
        client.side_effect = Exception("no route to host")

        with pytest.raises(SystemExit):
            update_connection(module, _blade([_target()]))

        assert _failure(module) == (
            "Failed to connect to remote array 10.0.0.2. Error: no route to host"
        )

    def test_refused_read_of_the_remote_name_is_reported(self, client):
        module = _module()
        remote = client.return_value = _remote()
        remote.get_arrays.side_effect = lambda **kwargs: _refused()

        with pytest.raises(SystemExit):
            update_connection(module, _blade([_target()]))

        assert _failure(module) == (
            "Failed to read the array name from 10.0.0.2. "
            "Error: Operation not permitted."
        )

    def test_refused_read_of_the_connection_is_reported(self, client):
        module = _module()
        blade = _blade([_target()])
        blade.get_array_connections.side_effect = lambda **kwargs: _refused()
        client.return_value = _remote()

        with pytest.raises(SystemExit):
            update_connection(module, blade)

        assert _failure(module) == (
            "Failed to read the array connections. Error: Operation not permitted."
        )

    def test_connection_that_is_not_listed_is_reported(self, client):
        module = _module()
        client.return_value = _remote()

        with pytest.raises(SystemExit):
            update_connection(module, _blade())

        assert _failure(module) == "No connection to remote array peer-array found"

    def test_replica_links_stop_encryption(self, client):
        module = _module(encrypted=True)
        blade = _blade([_target()])
        blade.get_file_system_replica_links.side_effect = lambda **kwargs: _ok(total=1)
        client.return_value = _remote()

        with pytest.raises(SystemExit):
            update_connection(module, blade)

        assert "file system replica links exist" in _failure(module)
        assert _writes(blade) == []

    def test_refused_read_of_the_replica_links_is_reported(self, client):
        module = _module(encrypted=True)
        blade = _blade([_target()])
        blade.get_file_system_replica_links.side_effect = lambda **kwargs: _refused()
        client.return_value = _remote()

        with pytest.raises(SystemExit):
            update_connection(module, blade)

        assert _failure(module) == (
            "Failed to read the file system replica links. "
            "Error: Operation not permitted."
        )
        assert _writes(blade) == []

    def test_refused_read_of_the_bucket_links_is_reported(self, client):
        module = _module(default_limit="5M")
        blade = _blade([_target()])
        blade.get_bucket_replica_links.side_effect = lambda **kwargs: _refused()
        client.return_value = _remote()

        with pytest.raises(SystemExit):
            update_connection(module, blade)

        assert _failure(module) == (
            "Failed to read the bucket replica links. Error: Operation not permitted."
        )
        assert _writes(blade) == []

    def test_bucket_links_matter_only_for_a_limit(self, client):
        """Without a bandwidth limit in the task the count is not used, so a
        refused read of it does not stop the run."""
        module = _module()
        blade = _blade([_target()])
        blade.get_bucket_replica_links.side_effect = lambda **kwargs: _refused()
        client.return_value = _remote()

        with pytest.raises(SystemExit):
            update_connection(module, blade)

        module.exit_json.assert_called_once_with(changed=False)
        module.fail_json.assert_not_called()

    def test_stored_address_order_is_not_a_change(self, client):
        """The array lists the replication addresses in its own order: a task
        that names none must not send them back in another order."""
        target = _target()
        target.replication_addresses = ["10.0.1.9", "10.0.1.10"]
        module = _module()
        blade = _blade([target])
        client.return_value = _remote()

        with pytest.raises(SystemExit):
            update_connection(module, blade)

        assert _writes(blade) == []
        module.exit_json.assert_called_once_with(changed=False)

    def test_context_is_sent_with_the_local_requests(self, client):
        module = _module(
            context="fleet-member", target_repl=["10.0.1.3"], default_limit="5M"
        )
        blade = _blade([_target()])
        client.return_value = _remote()

        with pytest.raises(SystemExit):
            update_connection(module, blade)

        blade.get_array_connections.assert_called_once_with(
            context_names=["fleet-member"], filter="remote.name='peer-array'"
        )
        blade.get_bucket_replica_links.assert_called_once_with(
            context_names=["fleet-member"]
        )
        assert blade.patch_array_connections.call_args[1]["context_names"] == [
            "fleet-member"
        ]

    def test_change_is_worked_out_from_the_connection_of_the_context(self, client):
        """The array that receives the request may be connected to the same
        target as the fleet member named by context: the change is worked out
        from the connection of the member, which is the one that is changed."""
        own = _target()
        own.replication_addresses = ["10.9.9.9"]
        member = _target()
        module = _module(context="fleet-member", encrypted=True)
        blade = _blade()
        blade.get_array_connections.side_effect = lambda **kwargs: _ok(
            [member] if kwargs.get("context_names") == ["fleet-member"] else [own]
        )
        client.return_value = _remote()

        with pytest.raises(SystemExit):
            update_connection(module, blade)

        blade.patch_array_connections.assert_called_once_with(
            remote_names=["peer-array"],
            array_connection={"encrypted": True},
            context_names=["fleet-member"],
        )

    def test_default_limit_of_zero_removes_the_limit_with_a_null(self, client):
        """The array removes a limit for an explicit null. A limit that is
        left out of the request stays, and a 0 would be kept as a limit of 0."""
        target = _target()
        target.throttle.default_limit = 5242880
        module = _module(default_limit="0")
        blade = _blade([target])
        client.return_value = _remote()

        with pytest.raises(SystemExit):
            update_connection(module, blade)

        assert _patched(blade) == {"throttle": {"default_limit": None}}
        assert blade.patch_array_connections.call_args[1]["remote_names"] == [
            "peer-array"
        ]
        module.exit_json.assert_called_once_with(changed=True)

    def test_default_limit_of_zero_leaves_the_window_limit_alone(self, client):
        """The request that removes a limit holds what changes and no more."""
        target = _target()
        target.throttle.default_limit = 5242880
        target.throttle.window_limit = 10485760
        target.throttle.window.start = 3600000
        target.throttle.window.end = 25200000
        module = _module(default_limit="0")
        blade = _blade([target])
        client.return_value = _remote()

        with pytest.raises(SystemExit):
            update_connection(module, blade)

        assert _patched(blade) == {"throttle": {"default_limit": None}}

    def test_removal_is_sent_with_the_context(self, client):
        target = _target()
        target.throttle.default_limit = 5242880
        module = _module(context="fleet-member", default_limit="0")
        blade = _blade([target])
        client.return_value = _remote()

        with pytest.raises(SystemExit):
            update_connection(module, blade)

        assert _patched(blade) == {"throttle": {"default_limit": None}}
        assert blade.patch_array_connections.call_args[1]["context_names"] == [
            "fleet-member"
        ]

    def test_removal_is_sent_with_the_other_changes(self, client):
        target = _target()
        target.throttle.default_limit = 5242880
        module = _module(default_limit="0", encrypted=True, target_repl=["10.0.1.3"])
        blade = _blade([target])
        client.return_value = _remote()

        with pytest.raises(SystemExit):
            update_connection(module, blade)

        assert _patched(blade) == {
            "replication_addresses": ["10.0.1.3"],
            "encrypted": True,
            "throttle": {"default_limit": None},
        }

    def test_default_limit_of_zero_in_check_mode_sends_nothing(self, client):
        target = _target()
        target.throttle.default_limit = 5242880
        module = _module(check_mode=True, default_limit="0")
        blade = _blade([target])
        remote = client.return_value = _remote()

        with pytest.raises(SystemExit):
            update_connection(module, blade)

        assert _writes(blade) == []
        assert _writes(remote) == []
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize(
        "times", [{}, {"window_start": "1AM", "window_end": "12AM"}]
    )
    def test_window_limit_of_zero_removes_the_limit_and_its_window(self, client, times):
        """The array holds a window limit and its window together, so both go,
        each with an explicit null. Window times in the task are not used."""
        target = _target()
        target.throttle.window_limit = 10485760
        target.throttle.window.start = 0
        target.throttle.window.end = 25200000
        module = _module(window_limit="0", **times)
        blade = _blade([target])
        client.return_value = _remote()

        with pytest.raises(SystemExit):
            update_connection(module, blade)

        assert _patched(blade) == {
            "throttle": {
                "window_limit": None,
                "window": {"start": None, "end": None},
            }
        }
        module.exit_json.assert_called_once_with(changed=True)

    def test_window_limit_of_zero_leaves_the_default_limit_alone(self, client):
        target = _target()
        target.throttle.default_limit = 5242880
        target.throttle.window_limit = 10485760
        target.throttle.window.start = 3600000
        target.throttle.window.end = 25200000
        module = _module(window_limit="0")
        blade = _blade([target])
        client.return_value = _remote()

        with pytest.raises(SystemExit):
            update_connection(module, blade)

        assert _patched(blade) == {
            "throttle": {
                "window_limit": None,
                "window": {"start": None, "end": None},
            }
        }

    def test_default_limit_of_zero_next_to_another_window(self, client):
        """A window limit and its window are sent together, as the array
        takes them, also when only one of the three values changes."""
        target = _target()
        target.throttle.default_limit = 5242880
        target.throttle.window_limit = 10485760
        target.throttle.window.start = 3600000
        target.throttle.window.end = 25200000
        module = _module(default_limit="0", window_start="12AM")
        blade = _blade([target])
        client.return_value = _remote()

        with pytest.raises(SystemExit):
            update_connection(module, blade)

        assert _patched(blade) == {
            "throttle": {
                "default_limit": None,
                "window_limit": 10485760,
                "window": {"start": 0, "end": 25200000},
            }
        }

    def test_limits_of_zero_remove_both_limits(self, client):
        target = _target()
        target.throttle.default_limit = 5242880
        target.throttle.window_limit = 10485760
        target.throttle.window.start = 3600000
        target.throttle.window.end = 25200000
        module = _module(default_limit="0", window_limit="0")
        blade = _blade([target])
        client.return_value = _remote()

        with pytest.raises(SystemExit):
            update_connection(module, blade)

        assert _patched(blade)["throttle"] == {
            "default_limit": None,
            "window_limit": None,
            "window": {"start": None, "end": None},
        }

    def test_limit_of_zero_next_to_a_new_limit(self, client):
        """One limit is removed and the other set in the same request."""
        target = _target()
        target.throttle.window_limit = 10485760
        target.throttle.window.start = 3600000
        target.throttle.window.end = 25200000
        module = _module(default_limit="5M", window_limit="0")
        blade = _blade([target])
        client.return_value = _remote()

        with pytest.raises(SystemExit):
            update_connection(module, blade)

        assert _patched(blade)["throttle"] == {
            "default_limit": 5242880,
            "window_limit": None,
            "window": {"start": None, "end": None},
        }

    def test_window_times_are_not_used_with_a_window_limit_of_zero(self, client):
        """On a connection without a window limit there is no window to
        remove, and none is set without a limit."""
        module = _module(window_limit="0", window_start="1AM", window_end="7AM")
        blade = _blade([_target()])
        remote = client.return_value = _remote()

        with pytest.raises(SystemExit):
            update_connection(module, blade)

        assert _writes(blade) == []
        assert _writes(remote) == []
        module.exit_json.assert_called_once_with(changed=False)

    def test_stored_default_limit_of_zero_is_removed(self, client):
        """An array can hold a limit of 0. It is a limit, not the absence of
        one, so a task that asks for no limit removes it."""
        target = _target()
        target.throttle.default_limit = 0
        module = _module(default_limit="0")
        blade = _blade([target])
        client.return_value = _remote()

        with pytest.raises(SystemExit):
            update_connection(module, blade)

        assert _patched(blade) == {"throttle": {"default_limit": None}}
        module.exit_json.assert_called_once_with(changed=True)

    def test_stored_window_limit_of_zero_is_removed(self, client):
        target = _target()
        target.throttle.window_limit = 0
        target.throttle.window.start = 3600000
        target.throttle.window.end = 25200000
        module = _module(window_limit="0")
        blade = _blade([target])
        client.return_value = _remote()

        with pytest.raises(SystemExit):
            update_connection(module, blade)

        assert _patched(blade) == {
            "throttle": {
                "window_limit": None,
                "window": {"start": None, "end": None},
            }
        }
        module.exit_json.assert_called_once_with(changed=True)

    def test_stored_limit_of_zero_stays_when_the_task_names_no_limit(self, client):
        target = _target()
        target.throttle.default_limit = 0
        module = _module()
        blade = _blade([target])
        client.return_value = _remote()

        with pytest.raises(SystemExit):
            update_connection(module, blade)

        assert _writes(blade) == []
        module.exit_json.assert_called_once_with(changed=False)

    def test_limit_replaces_a_stored_limit_of_zero(self, client):
        target = _target()
        target.throttle.default_limit = 0
        module = _module(default_limit="5M")
        blade = _blade([target])
        client.return_value = _remote()

        with pytest.raises(SystemExit):
            update_connection(module, blade)

        assert _patched(blade) == {"throttle": {"default_limit": 5242880}}
        module.exit_json.assert_called_once_with(changed=True)

    def test_update_without_a_removal_sends_no_null(self, client):
        """A 0 on a connection without that limit removes nothing: what is
        not set is left out of the request, as before."""
        module = _module(default_limit="0", target_repl=["10.0.1.3"])
        blade = _blade([_target()])
        client.return_value = _remote()

        with pytest.raises(SystemExit):
            update_connection(module, blade)

        assert _patched(blade) == {"replication_addresses": ["10.0.1.3"]}

    @pytest.mark.parametrize("option", ["default_limit", "window_limit"])
    def test_limit_of_zero_without_a_stored_limit_is_no_change(self, client, option):
        """The array lists no limit for a connection that has none: asking for
        none is then no change, on every run."""
        module = _module(**{option: "0"})
        blade = _blade([_target()])
        remote = client.return_value = _remote()

        with pytest.raises(SystemExit):
            update_connection(module, blade)

        assert _writes(blade) == []
        assert _writes(remote) == []
        module.exit_json.assert_called_once_with(changed=False)

    @pytest.mark.parametrize("option", ["default_limit", "window_limit"])
    def test_limit_of_zero_is_not_stopped_by_bucket_links(self, client, option):
        """Bucket replica links stop a change of the limits. A 0 on a
        connection without that limit changes nothing."""
        module = _module(**{option: "0"})
        blade = _blade([_target()])
        blade.get_bucket_replica_links.side_effect = lambda **kwargs: _ok(total=1)
        client.return_value = _remote()

        with pytest.raises(SystemExit):
            update_connection(module, blade)

        module.fail_json.assert_not_called()
        assert _writes(blade) == []
        module.exit_json.assert_called_once_with(changed=False)

    @pytest.mark.parametrize(
        "stored, task",
        [
            ({}, {"default_limit": "5M"}),
            ({}, {"window_limit": "5M", "window_start": "1AM", "window_end": "7AM"}),
            ({"default_limit": 5242880}, {"default_limit": "10M"}),
            ({"default_limit": 5242880}, {"default_limit": "0"}),
            ({"default_limit": 0}, {"default_limit": "0"}),
            ({"window_limit": 10485760}, {"window_limit": "0"}),
            ({"window_limit": 10485760}, {"window_start": "1AM"}),
        ],
    )
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_bucket_links_stop_every_change_of_the_limits(
        self, client, check_mode, stored, task
    ):
        """The array refuses to set, change or remove a limit while bucket
        replica links exist. The module says so before it sends anything, and
        in check mode."""
        target = _target()
        for field, value in stored.items():
            setattr(target.throttle, field, value)
        if "window_limit" in stored:
            target.throttle.window.start = 0
            target.throttle.window.end = 25200000
        module = _module(check_mode=check_mode, **task)
        blade = _blade([target])
        blade.get_bucket_replica_links.side_effect = lambda **kwargs: _ok(total=1)
        remote = client.return_value = _remote()

        with pytest.raises(SystemExit):
            update_connection(module, blade)

        assert _failure(module) == (
            "Cannot set throttling on an array connection if bucket replica "
            "links exist"
        )
        module.exit_json.assert_not_called()
        assert _writes(blade) == []
        assert _writes(remote) == []

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_refused_read_of_the_bucket_links_stops_a_removal(self, client, check_mode):
        target = _target()
        target.throttle.default_limit = 5242880
        module = _module(check_mode=check_mode, default_limit="0")
        blade = _blade([target])
        blade.get_bucket_replica_links.side_effect = lambda **kwargs: _refused()
        client.return_value = _remote()

        with pytest.raises(SystemExit):
            update_connection(module, blade)

        assert _failure(module) == (
            "Failed to read the bucket replica links. Error: Operation not permitted."
        )
        assert _writes(blade) == []

    def test_bucket_links_do_not_stop_another_change(self, client):
        """The limits stay as they are, so the links are not even read."""
        module = _module(target_repl=["10.0.1.3"])
        blade = _blade([_target()])
        blade.get_bucket_replica_links.side_effect = lambda **kwargs: _ok(total=1)
        client.return_value = _remote()

        with pytest.raises(SystemExit):
            update_connection(module, blade)

        blade.get_bucket_replica_links.assert_not_called()
        assert _patched(blade) == {"replication_addresses": ["10.0.1.3"]}
        module.exit_json.assert_called_once_with(changed=True)

    def test_stored_default_limit_is_no_change(self, client):
        target = _target()
        target.throttle.default_limit = 5242880
        module = _module(default_limit="5M")
        blade = _blade([target])
        client.return_value = _remote()

        with pytest.raises(SystemExit):
            update_connection(module, blade)

        assert _writes(blade) == []
        module.exit_json.assert_called_once_with(changed=False)

    def test_another_default_limit_is_sent(self, client):
        target = _target()
        target.throttle.default_limit = 5242880
        module = _module(default_limit="10M")
        blade = _blade([target])
        client.return_value = _remote()

        with pytest.raises(SystemExit):
            update_connection(module, blade)

        assert _patched(blade) == {"throttle": {"default_limit": 10485760}}
        module.exit_json.assert_called_once_with(changed=True)


def _run_main(module, blade):
    """Run main() and return the mock of the login to the local array."""
    with patch(MOD + ".AnsibleModule", return_value=module), patch(
        MOD + ".get_system", return_value=blade
    ) as login:
        with pytest.raises(SystemExit):
            main()
    return login


class TestMain:
    def test_check_mode_present_sends_no_write_to_either_array(self, client):
        module = _module(check_mode=True)
        blade = _blade()
        remote = client.return_value = _remote()

        _run_main(module, blade)

        assert _writes(blade) == []
        assert _writes(remote) == []
        module.exit_json.assert_called_once_with(changed=True)

    def test_present_connects_once(self, client):
        module = _module()
        blade = _blade()
        remote = client.return_value = _remote()

        _run_main(module, blade)

        assert _writes(remote) == ["post_array_connections_connection_key"]
        assert _writes(blade) == ["post_array_connections"]
        module.exit_json.assert_called_once_with(changed=True)

    def test_absent_and_not_connected_is_unchanged(self, client):
        module = _module(state="absent", target_url="192.0.2.1", target_api=None)
        blade = _blade([_target()])

        _run_main(module, blade)

        client.assert_not_called()
        assert _writes(blade) == []
        module.exit_json.assert_called_once_with(changed=False)

    def test_absent_check_mode_sends_nothing(self, client):
        module = _module(check_mode=True, state="absent", target_api=None)
        blade = _blade([_target()])

        _run_main(module, blade)

        client.assert_not_called()
        assert _writes(blade) == []
        module.exit_json.assert_called_once_with(changed=True)

    def test_fleet_member_uses_its_own_name_as_context(self, client):
        module = _module(state="absent", target_url="192.0.2.1", target_api=None)
        blade = _blade()
        blade.get_fleets.side_effect = lambda **kwargs: _ok([Mock()])

        _run_main(module, blade)

        blade.get_array_connections.assert_called_once_with(
            context_names=["local-array"]
        )
        module.exit_json.assert_called_once_with(changed=False)

    def test_refused_read_of_the_array_name_is_reported(self, client):
        module = _module(state="absent", target_url="192.0.2.1", target_api=None)
        blade = _blade()
        blade.get_fleets.side_effect = lambda **kwargs: _ok([Mock()])
        blade.get_arrays.side_effect = lambda **kwargs: _refused()

        _run_main(module, blade)

        assert _failure(module) == (
            "Failed to read the array name. Error: Operation not permitted."
        )
        blade.get_array_connections.assert_not_called()

    def test_refused_read_of_the_connections_is_reported(self, client):
        module = _module(state="absent", target_url="192.0.2.1", target_api=None)
        blade = _blade()
        blade.get_array_connections.side_effect = lambda **kwargs: _refused()

        _run_main(module, blade)

        assert _failure(module) == (
            "Failed to read the array connections. Error: Operation not permitted."
        )

    @pytest.mark.parametrize(
        "option, value, reason",
        [
            ("window_start", "25AM", "Hour must be 1-12, got 25"),
            ("window_start", "13PM", "Hour must be 1-12, got 13"),
            ("window_start", "noon", "Invalid time format: noon"),
            ("window_start", "1:30AM", "Invalid clock format: 1:30AM"),
            ("window_end", "0AM", "Hour must be 1-12, got 0"),
            ("window_end", "7", "Invalid time format: 7"),
        ],
    )
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_invalid_window_time_is_refused_before_any_request(
        self, client, clock, check_mode, option, value, reason
    ):
        """The task alone decides it, so no array is contacted, and check
        mode and the real run agree."""
        module = _module(check_mode=check_mode, window_limit="28G", **{option: value})
        blade = _blade([_target()])

        login = _run_main(module, blade)

        assert _failure(module) == (
            "{0} {1} is not a valid time: {2}. Give the hour, "
            "for example 1AM or 11PM".format(option, value, reason)
        )
        module.exit_json.assert_not_called()
        login.assert_not_called()
        client.assert_not_called()
        assert blade.method_calls == []

    def test_valid_window_times_are_sent_with_a_new_connection(self, client, clock):
        module = _module(window_limit="28G", window_start="11PM", window_end="12PM")
        blade = _blade()
        client.return_value = _remote()

        _run_main(module, blade)

        module.fail_json.assert_not_called()
        assert blade.post_array_connections.call_args[1]["array_connection"][
            "throttle"
        ] == {
            "window_limit": 30064771072,
            "window": {"start": 82800000, "end": 43200000},
        }
        module.exit_json.assert_called_once_with(changed=True)

    def test_valid_window_times_are_sent_with_an_update(self, client, clock):
        target = _target()
        target.throttle.window_limit = 10485760
        target.throttle.window.start = 3600000
        target.throttle.window.end = 25200000
        module = _module(window_start="2AM", window_end="08AM")
        blade = _blade([target])
        client.return_value = _remote()

        _run_main(module, blade)

        module.fail_json.assert_not_called()
        assert _patched(blade) == {
            "throttle": {
                "window_limit": 10485760,
                "window": {"start": 7200000, "end": 28800000},
            }
        }
        module.exit_json.assert_called_once_with(changed=True)

    def test_absent_disconnects_an_incompatible_connection(self, client):
        module = _module(state="absent", target_api=None)
        blade = _blade([_target(status="incompatible")])

        _run_main(module, blade)

        client.assert_not_called()
        blade.delete_array_connections.assert_called_once_with(
            remote_names=["peer-array"]
        )
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_present_does_not_connect_again_to_an_incompatible_connection(
        self, client, check_mode
    ):
        """The connection is there, so it is compared with the task like any
        other: no connection key is asked for and no second connection made."""
        module = _module(check_mode=check_mode)
        blade = _blade([_target(status="incompatible")])
        remote = client.return_value = _remote()

        _run_main(module, blade)

        assert _writes(remote) == []
        assert _writes(blade) == []
        module.exit_json.assert_called_once_with(changed=False)

    def test_present_updates_an_incompatible_connection(self, client):
        module = _module(target_repl=["10.0.1.3"])
        blade = _blade([_target(status="incompatible")])
        remote = client.return_value = _remote()

        _run_main(module, blade)

        assert _writes(remote) == []
        assert _writes(blade) == ["patch_array_connections"]
        module.exit_json.assert_called_once_with(changed=True)

    def test_absent_removes_only_the_connection_at_that_address(self, client):
        """An incompatible connection is removed by the name of its own remote
        array: a connection to another array at another address stays."""
        stale = _target(management_address="10.0.0.9", status="incompatible")
        stale.remote.name = "old-array"
        module = _module(state="absent", target_url="10.0.0.9", target_api=None)
        blade = _blade([stale, _target()])

        _run_main(module, blade)

        client.assert_not_called()
        assert _writes(blade) == ["delete_array_connections"]
        blade.delete_array_connections.assert_called_once_with(
            remote_names=["old-array"]
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_absent_leaves_an_incompatible_connection_at_another_address(self, client):
        stale = _target(management_address="10.0.0.9", status="incompatible")
        stale.remote.name = "old-array"
        module = _module(state="absent", target_api=None)
        blade = _blade([stale, _target()])

        _run_main(module, blade)

        client.assert_not_called()
        assert _writes(blade) == ["delete_array_connections"]
        blade.delete_array_connections.assert_called_once_with(
            remote_names=["peer-array"]
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_present_leaves_an_incompatible_connection_at_another_address(self, client):
        stale = _target(management_address="10.0.0.9", status="incompatible")
        stale.remote.name = "old-array"
        connections = [stale, _target()]
        module = _module()
        blade = _blade(connections)
        blade.get_array_connections.side_effect = _by_remote_name(connections)
        remote = client.return_value = _remote()

        _run_main(module, blade)

        assert _writes(remote) == []
        assert _writes(blade) == []
        module.exit_json.assert_called_once_with(changed=False)

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_present_fails_when_the_connection_is_with_another_array(
        self, client, check_mode
    ):
        """The connection at target_url was formed with an array of another
        name than the array that answers there now. It is not updated, and no
        connection key or second connection is asked for."""
        stale = _target(status="incompatible")
        stale.remote.name = "old-array"
        module = _module(check_mode=check_mode)
        blade = _blade([stale])
        blade.get_array_connections.side_effect = _by_remote_name([stale])
        remote = client.return_value = _remote()

        _run_main(module, blade)

        assert _failure(module) == "No connection to remote array peer-array found"
        assert _writes(remote) == []
        assert _writes(blade) == []


# Values of the window times and the bandwidth limits that a connection is
# refused for: a time that is no hour, a limit outside 5MB to 28GB, a limit
# that is no size.
UNUSED_BY_A_DISCONNECT = [
    {"window_start": "25AM"},
    {"window_end": "noon"},
    {"window_limit": "28G", "window_start": "1:30AM", "window_end": "7"},
    {"default_limit": "1K"},
    {"default_limit": "30G"},
    {"window_limit": "1M"},
    {"default_limit": "fast"},
    {"window_limit": "10 apples"},
]
NOT_IN_FLEET = "Cannot find array in fleet"


class TestAbsent:
    """state=absent uses the address of the remote array and nothing else"""

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("options", UNUSED_BY_A_DISCONNECT)
    def test_disconnect_does_not_check_the_times_and_limits(
        self, client, clock, options, check_mode
    ):
        module = _module(
            check_mode=check_mode, state="absent", target_api=None, **options
        )
        blade = _blade([_target()])

        _run_main(module, blade)

        module.fail_json.assert_not_called()
        client.assert_not_called()
        if check_mode:
            assert _writes(blade) == []
        else:
            assert _writes(blade) == ["delete_array_connections"]
            blade.delete_array_connections.assert_called_once_with(
                remote_names=["peer-array"]
            )
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("options", UNUSED_BY_A_DISCONNECT)
    def test_array_that_is_not_connected_is_unchanged_whatever_the_times_and_limits(
        self, client, clock, options, check_mode
    ):
        module = _module(
            check_mode=check_mode,
            state="absent",
            target_url="192.0.2.1",
            target_api=None,
            **options
        )
        blade = _blade([_target()])

        _run_main(module, blade)

        module.fail_json.assert_not_called()
        client.assert_not_called()
        assert _writes(blade) == []
        module.exit_json.assert_called_once_with(changed=False)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "options, message",
        [
            ({"default_limit": "1K"}, "Default Bandwidth must be between 5MB and 28GB"),
            (
                {"default_limit": "30G"},
                "Default Bandwidth must be between 5MB and 28GB",
            ),
            ({"window_limit": "1M"}, "Window Bandwidth must be between 5MB and 28GB"),
        ],
    )
    def test_connection_still_checks_the_limits(
        self, client, options, message, check_mode
    ):
        module = _module(check_mode=check_mode, **options)
        blade = _blade()
        remote = client.return_value = _remote()

        _run_main(module, blade)

        assert _failure(module) == message
        module.exit_json.assert_not_called()
        assert _writes(blade) == []
        assert _writes(remote) == []

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("state", ["absent", "present"])
    def test_context_that_is_not_in_the_fleet_is_named(self, client, state, check_mode):
        """It fails in every state: an array that is not in the fleet cannot
        be asked what it is connected to."""
        module = _module(check_mode=check_mode, state=state, context="fb-west")
        blade = _blade([_target()])
        blade.get_array_connections.side_effect = lambda **kwargs: _refused(
            NOT_IN_FLEET
        )

        _run_main(module, blade)

        assert _failure(module) == (
            "Array fb-west named in context is not in the fleet. "
            "Error: Cannot find array in fleet"
        )
        module.exit_json.assert_not_called()
        blade.get_array_connections.assert_called_once_with(context_names=["fb-west"])
        client.assert_not_called()
        assert _writes(blade) == []

    def test_answer_of_the_remote_array_is_reported_as_it_is(self, client):
        """The array at target_url is sent no context."""
        module = _module(context="fb-west")
        remote = client.return_value = _remote()
        remote.get_arrays.side_effect = lambda **kwargs: _refused(NOT_IN_FLEET)

        _run_main(module, _blade())

        assert _failure(module) == (
            "Failed to read the array name from 10.0.0.2. "
            "Error: Cannot find array in fleet"
        )

    def test_refused_read_without_a_context_keeps_its_message(self, client):
        module = _module(state="absent", target_api=None)
        blade = _blade([_target()])
        blade.get_array_connections.side_effect = lambda **kwargs: _refused(
            NOT_IN_FLEET
        )

        _run_main(module, blade)

        assert _failure(module) == (
            "Failed to read the array connections. Error: Cannot find array in fleet"
        )

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_every_request_of_a_disconnect_carries_the_context(
        self, client, check_mode
    ):
        module = _module(
            check_mode=check_mode, state="absent", target_api=None, context="fb-east"
        )
        blade = _blade([_target()])

        _run_main(module, blade)

        module.exit_json.assert_called_once_with(changed=True)
        assert len(blade.method_calls) == (2 if check_mode else 3)
        for request in blade.method_calls:
            assert request[2]["context_names"] == ["fb-east"]
        blade.get_fleets.assert_not_called()

    def test_no_request_of_a_disconnect_carries_a_context_that_is_not_given(
        self, client
    ):
        module = _module(state="absent", target_api=None)
        blade = _blade([_target()])

        _run_main(module, blade)

        module.exit_json.assert_called_once_with(changed=True)
        assert [request[0] for request in blade.method_calls] == [
            "get_fleets",
            "get_array_connections",
            "get_arrays",
            "delete_array_connections",
        ]
        for request in blade.method_calls:
            assert "context_names" not in request[2]

    def test_module_runs_with_the_name_helper_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        assert (
            sys.modules[MOD].absent_unless_one_object_name
            is real_common.absent_unless_one_object_name
        )

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("target_api", [None, REMOTE_TOKEN])
    @pytest.mark.parametrize("target_url", ["", "  "])
    def test_empty_address_is_the_address_of_no_array(
        self, client, target_url, target_api, check_mode
    ):
        """No connection is the one of the task, also on an array that holds
        a connection another array formed: no array is asked."""
        module = _module(
            check_mode=check_mode,
            state="absent",
            target_url=target_url,
            target_api=target_api,
        )
        blade = _blade([_target(management_address=None), _target()])

        login = _run_main(module, blade)

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once_with(
            "target_url {0!r} is not the name of one object: it is empty. "
            "Nothing was removed.".format(target_url)
        )
        login.assert_not_called()
        client.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("target_url", ["10.0.0.2,10.0.0.3", "10.0.0.*"])
    def test_address_is_compared_as_it_is_given(self, client, target_url):
        """target_url is an address, not a name: it is never read as a list
        or a pattern and matches no connection."""
        module = _module(state="absent", target_url=target_url, target_api=None)
        blade = _blade([_target()])

        _run_main(module, blade)

        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        assert _writes(blade) == []

    def test_empty_address_is_left_to_the_connection_for_present(self, client):
        module = _module(target_url="")
        blade = _blade()
        client.return_value = _remote()

        login = _run_main(module, blade)

        module.warn.assert_not_called()
        login.assert_called_once()


class TestContextOnAnArrayWithoutFleets:
    """Below REST 2.17 an array has no fleets and no request carries a context.

    Every request of the task is carried out on the array that receives it.
    A context is ignored there, whatever array it names, for every state and
    in check mode: the task sends what it sends without a context.
    """

    # (the task, whether the array is connected to the target, its writes)
    TASKS = [
        (dict(), False, ["post_array_connections"]),
        (dict(default_limit="5M"), True, ["patch_array_connections"]),
        (dict(state="absent", target_api=None), True, ["delete_array_connections"]),
        (dict(state="absent", target_api=None), False, []),
    ]

    @staticmethod
    def _run(client, task, connected, context, api_version="2.16", check_mode=False):
        module = _module(check_mode=check_mode, context=context, **task)
        blade = _blade([_target()] if connected else [])
        remote = client.return_value = _remote()
        with patch(MOD + ".get_rest_api_version", return_value=api_version):
            _run_main(module, blade)
        return module, blade, remote

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("api_version", ["2.15", "2.16"])
    @pytest.mark.parametrize(
        "context",
        ["fb-west", "local-array,fb-west", "fleet1", "local-array", " LOCAL-ARRAY "],
    )
    @pytest.mark.parametrize("task,connected,writes", TASKS)
    def test_context_is_ignored(
        self, client, task, connected, writes, context, api_version, check_mode
    ):
        """What the same task sends without a context."""
        module, blade, remote = self._run(
            client, task, connected, context, api_version, check_mode
        )
        plain, twin, twin_remote = self._run(
            client, task, connected, "", api_version, check_mode
        )
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args == plain.exit_json.call_args
        assert _writes(blade) == ([] if check_mode else writes)
        assert blade.mock_calls == twin.mock_calls
        assert blade.mock_calls[0] == call.get_array_connections()
        assert remote.mock_calls == twin_remote.mock_calls
        for request in blade.method_calls:
            assert "context_names" not in request[2]

    @pytest.mark.parametrize("api_version", ["2.15", "2.16", "2.17", "2.30"])
    @pytest.mark.parametrize("task,connected,writes", TASKS)
    def test_task_without_a_context_does_not_read_the_name_of_the_array(
        self, client, task, connected, writes, api_version
    ):
        module, blade, remote = self._run(client, task, connected, "", api_version)
        module.fail_json.assert_not_called()
        assert _writes(blade) == writes
        # an array with fleets is asked for its fleet, an older one is not
        first = call.get_array_connections()
        if api_version in ("2.17", "2.30"):
            first = call.get_fleets()
        assert blade.mock_calls[0] == first
        for request in blade.method_calls:
            assert "context_names" not in request[2]

    @pytest.mark.parametrize("api_version", ["2.17", "2.24", "2.30"])
    @pytest.mark.parametrize("task,connected,writes", TASKS)
    def test_array_with_fleets_is_left_to_answer_for_the_context(
        self, client, task, connected, writes, api_version
    ):
        """Unchanged: from REST 2.17 every request carries the context and
        the name of the array is not read for it."""
        module, blade, remote = self._run(
            client, task, connected, "fb-west", api_version
        )
        module.fail_json.assert_not_called()
        assert _writes(blade) == writes
        assert blade.mock_calls[0] == call.get_array_connections(
            context_names=["fb-west"]
        )
        for request in blade.method_calls:
            assert request[2]["context_names"] == ["fb-west"]

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_what_the_task_alone_decides_comes_before_the_context(
        self, client, clock, check_mode
    ):
        """Unchanged: nothing is asked for a window time that is no time and
        for a removal without an address."""
        module = _module(check_mode=check_mode, context="fb-west", window_start="noon")
        blade = _blade()
        with patch(MOD + ".get_rest_api_version", return_value="2.16"):
            login = _run_main(module, blade)
        assert "window_start noon is not a valid time" in _failure(module)
        login.assert_not_called()
        assert blade.mock_calls == []

        module = _module(
            check_mode=check_mode, context="fb-west", state="absent", target_url=" "
        )
        with patch(MOD + ".get_rest_api_version", return_value="2.16"):
            login = _run_main(module, blade)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        login.assert_not_called()
        assert blade.mock_calls == []


SYNTAX_ERROR = "Syntax error in query."
INVALID_VALUE = "{0} is an invalid value for the specified attribute."
VALUE_LIST = re.compile(r'^\(\s*"[^"]*"(\s*,\s*"[^"]*")*\s*\)$')


def _connection_to(name):
    """An array connection that this array formed to the array called name"""
    target = _target()
    target.remote.name = name
    return target


def _filtered_by_remote_name(connections, everything=False):
    """A read of the array connections that takes a filter as the array does

    The value is quoted and ends at the next quote, it is compared whatever
    the letter case, a * stands for any text, a value in parentheses is a
    list of double-quoted values and any other value in parentheses is
    refused. ``everything`` answers with every connection whatever the
    filter says.
    """

    def read(**kwargs):
        found = list(connections)
        text = kwargs.get("filter")
        if text and not everything:
            term = re.match(r"^remote\.name='([^']*)'$", text)
            if not term:
                return _refused(SYNTAX_ERROR)
            value = term.group(1)
            if VALUE_LIST.match(value):
                listed = [entry.lower() for entry in re.findall('"([^"]*)"', value)]
                found = [item for item in found if item.remote.name.lower() in listed]
            elif value.startswith("(") and value.endswith(")"):
                return _refused(INVALID_VALUE.format(value))
            else:
                pattern = ".*".join(
                    re.escape(part) for part in value.lower().split("*")
                )
                found = [
                    item
                    for item in found
                    if re.fullmatch(pattern, item.remote.name.lower())
                ]
        return _ok(found)

    return read


def _remote_called(name):
    """The array at target_url, which gives itself the name"""
    remote = _remote()
    array = Mock(spec=["name"])
    array.name = name
    remote.get_arrays.side_effect = lambda **kwargs: _ok([array])
    return remote


class TestUpdateTakesTheConnectionToTheRemoteArrayOnly:
    """The connection that is compared and updated is the one to the array
    at target_url, whatever the filter on its name makes of that name"""

    def _held(self):
        return [_connection_to("peer-b"), _connection_to(REMOTE_NAME)]

    def test_module_compares_names_with_the_helper_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        assert sys.modules[MOD].same_object_name is real_common.same_object_name

    def test_what_the_stand_in_does_with_a_filter(self):
        read = _filtered_by_remote_name(self._held())

        def names(text):
            answer = read(filter=text)
            if answer.status_code != 200:
                return answer.errors[0].message
            return [item.remote.name for item in answer.items]

        assert names("remote.name='PEER-ARRAY'") == [REMOTE_NAME]
        assert names("remote.name='peer*'") == ["peer-b", REMOTE_NAME]
        assert names('remote.name=\'("x","peer-b")\'') == ["peer-b"]
        assert names("remote.name='(peer-b)'") == INVALID_VALUE.format("(peer-b)")
        assert names("remote.name='peer'b'") == SYNTAX_ERROR
        assert names("remote.name=' peer-b '") == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["peer*", "*", '("peer-b")', '("x","peer-array")'])
    def test_connection_to_another_array_is_not_taken(self, client, name, check_mode):
        module = _module(check_mode=check_mode, target_repl=["10.0.1.3"])
        blade = _blade()
        blade.get_array_connections.side_effect = _filtered_by_remote_name(self._held())
        client.return_value = _remote_called(name)

        with pytest.raises(SystemExit):
            update_connection(module, blade)

        assert _failure(module) == (
            "No connection to remote array {0} found".format(name)
        )
        assert _writes(blade) == []

    @pytest.mark.parametrize("name", ["peer'array", "(peer-array)", '("peer-array")'])
    def test_name_a_filter_cannot_hold_is_left_out_of_it(self, client, name):
        module = _module()
        blade = _blade()
        blade.get_array_connections.side_effect = _filtered_by_remote_name(self._held())
        client.return_value = _remote_called(name)

        with pytest.raises(SystemExit):
            update_connection(module, blade)

        blade.get_array_connections.assert_called_once_with()
        assert _failure(module) == (
            "No connection to remote array {0} found".format(name)
        )

    def test_context_goes_with_a_read_without_a_filter(self, client):
        module = _module(context="fleet-member")
        blade = _blade()
        blade.get_array_connections.side_effect = _filtered_by_remote_name(self._held())
        client.return_value = _remote_called("peer'array")

        with pytest.raises(SystemExit):
            update_connection(module, blade)

        blade.get_array_connections.assert_called_once_with(
            context_names=["fleet-member"]
        )

    @pytest.mark.parametrize("name", [REMOTE_NAME, "PEER-ARRAY", "Peer-Array"])
    def test_connection_is_found_in_any_letter_case_with_the_same_filter(
        self, client, name
    ):
        module = _module(target_repl=["10.0.1.3"])
        blade = _blade()
        blade.get_array_connections.side_effect = _filtered_by_remote_name(self._held())
        client.return_value = _remote_called(name)

        with pytest.raises(SystemExit):
            update_connection(module, blade)

        blade.get_array_connections.assert_called_once_with(
            filter="remote.name='{0}'".format(name)
        )
        blade.patch_array_connections.assert_called_once()
        assert blade.patch_array_connections.call_args[1]["remote_names"] == [name]
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_only_the_named_connection_is_compared_whatever_is_answered(
        self, client, check_mode
    ):
        """An array that answers with every connection: the first of them has
        other replication addresses than the connection of the task."""
        other = _connection_to("peer-b")
        other.replication_addresses = ["10.0.9.9"]
        module = _module(check_mode=check_mode, target_repl=["10.0.1.2"])
        blade = _blade()
        blade.get_array_connections.side_effect = _filtered_by_remote_name(
            [other, _connection_to(REMOTE_NAME)], everything=True
        )
        client.return_value = _remote()

        with pytest.raises(SystemExit):
            update_connection(module, blade)

        module.exit_json.assert_called_once_with(changed=False)
        assert _writes(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("first", ["PEER-ARRAY", REMOTE_NAME])
    def test_connection_spelled_as_the_remote_array_names_itself_is_compared(
        self, client, first, check_mode
    ):
        """Two connected arrays whose names differ in letter case only: the
        filter answers with both connections. The one to the other array
        has other replication addresses than the task asks for."""
        second = REMOTE_NAME if first != REMOTE_NAME else "PEER-ARRAY"
        held = [_connection_to(first), _connection_to(second)]
        for connection in held:
            if connection.remote.name != REMOTE_NAME:
                connection.replication_addresses = ["10.0.9.9"]
        module = _module(check_mode=check_mode, target_repl=["10.0.1.2"])
        blade = _blade()
        blade.get_array_connections.side_effect = _filtered_by_remote_name(held)
        client.return_value = _remote()

        with pytest.raises(SystemExit):
            update_connection(module, blade)

        blade.get_array_connections.assert_called_once_with(
            filter="remote.name='{0}'".format(REMOTE_NAME)
        )
        module.exit_json.assert_called_once_with(changed=False)
        assert _writes(blade) == []

    def test_connection_in_another_letter_case_is_taken_when_it_is_the_only_one(
        self, client
    ):
        """As before: the first connection the array answers with."""
        held = [_connection_to("PEER-ARRAY"), _connection_to("Peer-Array")]
        held[0].replication_addresses = ["10.0.9.9"]
        module = _module(check_mode=True, target_repl=["10.0.9.9"])
        blade = _blade()
        blade.get_array_connections.side_effect = _filtered_by_remote_name(held)
        client.return_value = _remote()

        with pytest.raises(SystemExit):
            update_connection(module, blade)

        module.exit_json.assert_called_once_with(changed=False)


class TestDisconnectBeforeTheArraysTakeAContext:
    """From REST 2.17 the requests for the array connections carry the context.

    The read of the arrays takes a context from REST 2.22 only: before it the
    client of the SDK refuses the argument. A disconnect with a context, or
    on a member of a fleet, needs no such read there: the connection is
    removed from the array named in context.
    """

    BEFORE = ["2.17", "2.19", "2.21"]

    @staticmethod
    def _run(context, api_version, check_mode=False, fleet=False, refuse=False):
        """Disconnect from the target on an array whose client takes a
        context for the read of the arrays from REST 2.22, as the SDK does."""
        module = _module(
            check_mode=check_mode, state="absent", target_api=None, context=context
        )
        blade = _blade([_target()])
        local = Mock(spec=["name"])
        local.name = LOCAL_NAME

        def get_arrays(**kwargs):
            if "context_names" in kwargs and LooseVersion(api_version) < LooseVersion(
                "2.22"
            ):
                raise TypeError(
                    "get_arrays() got an unexpected keyword argument 'context_names'"
                )
            return _ok([local])

        blade.get_arrays.side_effect = get_arrays
        if fleet:
            blade.get_fleets.side_effect = lambda **kwargs: _ok([Mock()])
        if refuse:
            blade.delete_array_connections.return_value = _refused()
        with patch(MOD + ".get_rest_api_version", return_value=api_version):
            _run_main(module, blade)
        return module, blade

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("api_version", BEFORE)
    def test_disconnect_with_a_context_does_not_read_the_arrays(
        self, client, api_version, check_mode
    ):
        module, blade = self._run("fb-east", api_version, check_mode)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        blade.get_arrays.assert_not_called()
        wanted = [call.get_array_connections(context_names=["fb-east"])]
        if not check_mode:
            wanted.append(
                call.delete_array_connections(
                    remote_names=[REMOTE_NAME], context_names=["fb-east"]
                )
            )
        assert blade.mock_calls == wanted

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("api_version", BEFORE)
    def test_member_of_a_fleet_disconnects_without_a_context(
        self, client, api_version, check_mode
    ):
        """Its own name is the context: it is read once, without a context."""
        module, blade = self._run("", api_version, check_mode, fleet=True)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        wanted = [
            call.get_fleets(),
            call.get_arrays(),
            call.get_array_connections(context_names=[LOCAL_NAME]),
        ]
        if not check_mode:
            wanted.append(
                call.delete_array_connections(
                    remote_names=[REMOTE_NAME], context_names=[LOCAL_NAME]
                )
            )
        assert blade.mock_calls == wanted

    @pytest.mark.parametrize("api_version", BEFORE)
    def test_refused_disconnect_names_the_array_of_the_context(
        self, client, api_version
    ):
        module, blade = self._run("fb-east", api_version, refuse=True)
        assert _failure(module) == (
            "Failed to disconnect peer-array from fb-east. "
            "Error: Operation not permitted."
        )
        module.exit_json.assert_not_called()
        blade.get_arrays.assert_not_called()

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("api_version", BEFORE)
    def test_array_in_no_fleet_reads_its_name_without_a_context(
        self, client, api_version, check_mode
    ):
        """Unchanged: a task without a context on an array in no fleet."""
        module, blade = self._run("", api_version, check_mode)
        module.exit_json.assert_called_once_with(changed=True)
        wanted = [call.get_fleets(), call.get_array_connections(), call.get_arrays()]
        if not check_mode:
            wanted.append(call.delete_array_connections(remote_names=[REMOTE_NAME]))
        assert blade.mock_calls == wanted

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("api_version", ["2.22", "2.24", "2.30"])
    def test_arrays_are_read_with_the_context_where_they_take_one(
        self, client, api_version, check_mode
    ):
        """Unchanged from REST 2.22: the name comes from the array named in
        context, in check mode too."""
        module, blade = self._run("fb-east", api_version, check_mode)
        module.exit_json.assert_called_once_with(changed=True)
        wanted = [
            call.get_array_connections(context_names=["fb-east"]),
            call.get_arrays(context_names=["fb-east"]),
        ]
        if not check_mode:
            wanted.append(
                call.delete_array_connections(
                    remote_names=[REMOTE_NAME], context_names=["fb-east"]
                )
            )
        assert blade.mock_calls == wanted

    def test_refused_read_of_the_arrays_is_reported_where_they_take_a_context(
        self, client
    ):
        """Unchanged from REST 2.22."""
        module = _module(state="absent", target_api=None, context="fb-east")
        blade = _blade([_target()])
        blade.get_arrays.side_effect = lambda **kwargs: _refused()
        with patch(MOD + ".get_rest_api_version", return_value="2.22"):
            _run_main(module, blade)
        assert _failure(module) == (
            "Failed to read the array name. Error: Operation not permitted."
        )
        assert _writes(blade) == []


NO_SIZES = ["abc", "5X", "5Mb", "-5M", "M", "  ", "five", "9" * 400]
NOT_A_SIZE = (
    "{0} {1} is not a valid size. Give the bytes as a number, or a number "
    "with a B, K, M or G unit, for example 5M or 28G"
)


class TestLimitThatIsNoSize:
    """A bandwidth limit the module cannot read as a size is decided by the
    task alone."""

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("option", ["default_limit", "window_limit"])
    @pytest.mark.parametrize("value", NO_SIZES)
    def test_limit_that_is_no_size_is_refused_before_any_request(
        self, client, option, value, check_mode
    ):
        module = _module(check_mode=check_mode, **{option: value})
        blade = _blade([_target()])

        login = _run_main(module, blade)

        assert _failure(module) == NOT_A_SIZE.format(option, value)
        module.exit_json.assert_not_called()
        login.assert_not_called()
        client.assert_not_called()
        assert blade.method_calls == []

    def test_first_limit_that_is_no_size_is_named(self, client):
        module = _module(default_limit="abc", window_limit="xyz")

        login = _run_main(module, _blade([_target()]))

        assert _failure(module) == NOT_A_SIZE.format("default_limit", "abc")
        login.assert_not_called()

    @pytest.mark.parametrize(
        "value, size",
        [
            ("5242880", 5242880),
            ("5M", 5242880),
            ("5MB", 5242880),
            ("5.5M", 5767168),
            ("1G", 1073741824),
            ("28G", 30064771072),
        ],
    )
    @pytest.mark.parametrize("option", ["default_limit", "window_limit"])
    def test_size_is_read_and_sent_as_before(self, client, option, value, size):
        module = _module(**{option: value})
        blade = _blade([_target()])
        client.return_value = _remote()

        login = _run_main(module, blade)

        module.fail_json.assert_not_called()
        login.assert_called_once()
        assert _patched(blade)["throttle"][option] == size
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("value", ["0", "0B", "0M", ""])
    @pytest.mark.parametrize("option", ["default_limit", "window_limit"])
    def test_no_limit_is_not_refused(self, client, option, value):
        """A 0 and an option given empty ask for no limit, as before."""
        module = _module(**{option: value})
        blade = _blade([_target()])
        client.return_value = _remote()

        login = _run_main(module, blade)

        module.fail_json.assert_not_called()
        login.assert_called_once()
        assert _writes(blade) == []
        module.exit_json.assert_called_once_with(changed=False)

    @pytest.mark.parametrize(
        "option, value, message",
        [
            ("default_limit", "1M", "Default Bandwidth must be between 5MB and 28GB"),
            ("default_limit", "29G", "Default Bandwidth must be between 5MB and 28GB"),
            ("window_limit", "1", "Window Bandwidth must be between 5MB and 28GB"),
        ],
    )
    def test_size_out_of_range_keeps_its_message(self, client, option, value, message):
        module = _module(**{option: value})
        blade = _blade([_target()])

        login = _run_main(module, blade)

        assert _failure(module) == message
        login.assert_called_once()
        assert _writes(blade) == []

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("option", ["default_limit", "window_limit"])
    def test_disconnect_does_not_read_the_limits(self, client, option, check_mode):
        module = _module(
            check_mode=check_mode, state="absent", target_api=None, **{option: "abc"}
        )
        blade = _blade([_target()])

        _run_main(module, blade)

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)


def _typed(kind, management_address=REMOTE_URL):
    """An array connection as an array with fleets lists it: with its type."""
    target = _target(management_address)
    target.type = kind
    return target


class TestConnectionType:
    """The connection a fleet holds to a member is listed next to the
    replication connections. It is never the connection of the task."""

    def test_fleet_management_connection_is_not_the_connection_of_the_task(
        self, client
    ):
        blade = _blade([_typed("fleet-management")])

        assert _check_connected(_module(), blade) is None
        client.assert_not_called()

    def test_fleet_management_connection_formed_by_the_remote_array_is_passed_over(
        self, client
    ):
        """Its array is not asked for its name, so target_api is not needed."""
        module = _module(state="absent", target_api=None)
        blade = _blade([_typed("fleet-management", management_address=None)])

        assert _check_connected(module, blade) is None
        client.assert_not_called()
        module.fail_json.assert_not_called()

    @pytest.mark.parametrize("first", ["fleet-management", "async-replication"])
    def test_replication_connection_is_found_next_to_a_fleet_management_connection(
        self, client, first
    ):
        fleet = _typed("fleet-management")
        replication = _typed("async-replication")
        listed = [fleet, replication]
        if first == "async-replication":
            listed.reverse()

        assert _check_connected(_module(), _blade(listed)) is replication

    @pytest.mark.parametrize("kind", ["async-replication", "another-type", None, ""])
    def test_connection_of_any_other_type_is_found_as_before(self, client, kind):
        target = _typed(kind)

        assert _check_connected(_module(), _blade([target])) is target

    def test_connection_listed_without_a_type_is_found_as_before(self, client):
        """An array without fleets lists no type."""
        target = _target()
        assert not hasattr(target, "type")

        assert _check_connected(_module(), _blade([target])) is target

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_absent_leaves_a_fleet_management_connection_alone(
        self, client, check_mode
    ):
        module = _module(check_mode=check_mode, state="absent", target_api=None)
        blade = _blade([_typed("fleet-management")])

        _run_main(module, blade)

        module.fail_json.assert_not_called()
        client.assert_not_called()
        assert _writes(blade) == []
        module.exit_json.assert_called_once_with(changed=False)

    def test_absent_removes_the_replication_connection_next_to_it(self, client):
        module = _module(state="absent", target_api=None)
        blade = _blade([_typed("fleet-management"), _typed("async-replication")])

        _run_main(module, blade)

        assert _writes(blade) == ["delete_array_connections"]
        blade.delete_array_connections.assert_called_once_with(
            remote_names=["peer-array"]
        )
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_present_connects_next_to_a_fleet_management_connection(
        self, client, check_mode
    ):
        """No replication connection exists, so one is created."""
        module = _module(check_mode=check_mode)
        blade = _blade([_typed("fleet-management")])
        remote = client.return_value = _remote()

        _run_main(module, blade)

        module.fail_json.assert_not_called()
        blade.patch_array_connections.assert_not_called()
        if check_mode:
            assert _writes(blade) == []
            assert _writes(remote) == []
        else:
            assert _writes(remote) == ["post_array_connections_connection_key"]
            assert _writes(blade) == ["post_array_connections"]
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("first", ["fleet-management", "async-replication"])
    def test_update_compares_the_replication_connection(self, client, first):
        fleet = _typed("fleet-management")
        fleet.throttle.default_limit = 10485760
        fleet.encrypted = True
        replication = _typed("async-replication")
        replication.throttle.default_limit = 5242880
        listed = [fleet, replication]
        if first == "async-replication":
            listed.reverse()
        module = _module(default_limit="5M")
        blade = _blade(listed)
        client.return_value = _remote()

        with pytest.raises(SystemExit):
            update_connection(module, blade)

        module.fail_json.assert_not_called()
        assert _writes(blade) == []
        module.exit_json.assert_called_once_with(changed=False)

    def test_update_finds_no_connection_in_a_fleet_management_connection(self, client):
        module = _module(default_limit="5M")
        blade = _blade([_typed("fleet-management")])
        client.return_value = _remote()

        with pytest.raises(SystemExit):
            update_connection(module, blade)

        assert _failure(module) == "No connection to remote array peer-array found"
        assert _writes(blade) == []


def _limited():
    """A connection with both limits: 5M, and 10M from 1AM to 7AM."""
    target = _target()
    target.throttle.default_limit = 5242880
    target.throttle.window_limit = 10485760
    target.throttle.window.start = 3600000
    target.throttle.window.end = 25200000
    return target


WINDOW = {"start": 3600000, "end": 25200000}


class TestUpdateSendsOnlyWhatDiffers:
    """An update holds the fields that differ and no others, so it cannot
    write a field the task does not change."""

    @pytest.mark.parametrize(
        "task, body",
        [
            ({"default_limit": "10M"}, {"throttle": {"default_limit": 10485760}}),
            (
                {"window_limit": "5M"},
                {"throttle": {"window_limit": 5242880, "window": WINDOW}},
            ),
            (
                {"window_start": "12AM"},
                {
                    "throttle": {
                        "window_limit": 10485760,
                        "window": {"start": 0, "end": 25200000},
                    }
                },
            ),
            (
                {"window_end": "1AM"},
                {
                    "throttle": {
                        "window_limit": 10485760,
                        "window": {"start": 3600000, "end": 3600000},
                    }
                },
            ),
            ({"encrypted": True}, {"encrypted": True}),
            ({"target_repl": ["10.0.1.3"]}, {"replication_addresses": ["10.0.1.3"]}),
            (
                {
                    "target_repl": ["10.0.1.3"],
                    "encrypted": True,
                    "default_limit": "10M",
                    "window_limit": "5M",
                },
                {
                    "replication_addresses": ["10.0.1.3"],
                    "encrypted": True,
                    "throttle": {
                        "default_limit": 10485760,
                        "window_limit": 5242880,
                        "window": WINDOW,
                    },
                },
            ),
            # the limits as they are stored, next to a change
            (
                {
                    "default_limit": "5M",
                    "window_limit": "10M",
                    "window_start": "1AM",
                    "window_end": "7AM",
                    "encrypted": True,
                },
                {"encrypted": True},
            ),
            # an update that removes a limit
            ({"default_limit": "0"}, {"throttle": {"default_limit": None}}),
            (
                {"default_limit": "0", "encrypted": True},
                {"encrypted": True, "throttle": {"default_limit": None}},
            ),
            (
                {"window_limit": "0", "target_repl": ["10.0.1.3"]},
                {
                    "replication_addresses": ["10.0.1.3"],
                    "throttle": {
                        "window_limit": None,
                        "window": {"start": None, "end": None},
                    },
                },
            ),
        ],
    )
    def test_update_sends_the_fields_that_differ(self, client, task, body):
        module = _module(**task)
        blade = _blade([_limited()])
        client.return_value = _remote()

        with pytest.raises(SystemExit):
            update_connection(module, blade)

        module.fail_json.assert_not_called()
        assert _patched(blade) == body
        assert blade.patch_array_connections.call_args[1]["remote_names"] == [
            "peer-array"
        ]
        module.exit_json.assert_called_once_with(changed=True)

    def test_first_window_limit_without_times_is_sent_with_its_window(self, client):
        """The array takes a window limit and a window only together: the
        window goes with the limit, as it always did."""
        module = _module(window_limit="10M")
        blade = _blade([_target()])
        client.return_value = _remote()

        with pytest.raises(SystemExit):
            update_connection(module, blade)

        assert _patched(blade) == {"throttle": {"window_limit": 10485760, "window": {}}}

    def test_update_that_removes_nothing_goes_through_the_models(self, client):
        """The models leave out what is not set, where a dict sends a null."""
        module = _module(window_limit="10M", encrypted=True)
        blade = _blade([_target()])
        client.return_value = _remote()

        with pytest.raises(SystemExit):
            update_connection(module, blade)

        body = blade.patch_array_connections.call_args[1]["array_connection"]
        assert isinstance(body, _Model)
        assert isinstance(body["throttle"], _Model)
        assert isinstance(body["throttle"]["window"], _Model)

    def test_update_that_removes_a_limit_is_a_plain_body(self, client):
        module = _module(default_limit="0", encrypted=True)
        blade = _blade([_limited()])
        client.return_value = _remote()

        with pytest.raises(SystemExit):
            update_connection(module, blade)

        body = blade.patch_array_connections.call_args[1]["array_connection"]
        assert not isinstance(body, _Model)
        assert body == {"encrypted": True, "throttle": {"default_limit": None}}

    @pytest.mark.parametrize(
        "task",
        [
            {},
            {"default_limit": "5M"},
            {"window_limit": "10M", "window_start": "1AM", "window_end": "7AM"},
            {"target_repl": ["10.0.1.2"]},
            {"encrypted": False},
        ],
    )
    def test_task_that_changes_nothing_sends_nothing(self, client, task):
        module = _module(**task)
        blade = _blade([_limited()])
        remote = client.return_value = _remote()

        with pytest.raises(SystemExit):
            update_connection(module, blade)

        assert _writes(blade) == []
        assert _writes(remote) == []
        module.exit_json.assert_called_once_with(changed=False)

    def test_context_goes_with_an_update_of_one_field(self, client):
        module = _module(context="fleet-member", default_limit="10M")
        blade = _blade([_limited()])
        client.return_value = _remote()

        with pytest.raises(SystemExit):
            update_connection(module, blade)

        blade.patch_array_connections.assert_called_once_with(
            remote_names=["peer-array"],
            array_connection={"throttle": {"default_limit": 10485760}},
            context_names=["fleet-member"],
        )
