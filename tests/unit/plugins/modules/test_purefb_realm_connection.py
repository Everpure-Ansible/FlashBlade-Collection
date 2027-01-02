# Copyright: (c) 2026, Everpure Ansible Team <pure-ansible-team@everpuredata.com>
# GNU General Public License v3.0+ (see COPYING.GPLv3 or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Unit tests for purefb_realm_connection module."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import sys
import fnmatch
import multiprocessing
import ctypes
import re
from contextlib import ExitStack, contextmanager
from unittest.mock import ANY, Mock, patch, MagicMock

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

from plugins.modules.purefb_realm_connection import (
    main,
    get_connection,
    connection_to_dict,
    _realm_not_there,
)

MODULE = "plugins.modules.purefb_realm_connection"

# Error texts the FlashBlade answers on Purity//FB 4.8.8 (REST 2.30)
REALM_MISSING = "Realm does not exist."
REALM_DESTROYED = "Realm has been destroyed."
REMOTE_REALM_MISSING = "Remote Realm does not exist."
NO_MATCHING_KEY = "Cannot find any connection that matches realm and key"
# What the FlashBlade answers, with status 400 as well, to a user whose role
# may not read realms
REALM_READ_REFUSED = (
    "Operation not permitted. Authorization for 'get' on "
    "'purestorage.com/api/v2/realms' is required."
)
# What the SDK reports for an error whose body is not JSON (not an array text)
NO_JSON_BODY = "Response is not a valid JSON"


class _Version:
    """Minimal LooseVersion stand-in so the REST gates compare real numbers."""

    def __init__(self, value):
        self.parts = [int(part) for part in str(value).split(".")]

    def __gt__(self, other):
        return self.parts > other.parts

    def __ge__(self, other):
        return self.parts >= other.parts

    def __lt__(self, other):
        return self.parts < other.parts

    def __le__(self, other):
        return self.parts <= other.parts

    def __eq__(self, other):
        return self.parts == other.parts


def _base_params(**overrides):
    params = {
        "realm": "finance",
        "remote_realm": "finance-dr",
        "state": "present",
        "target_url": None,
        "target_api": None,
        "connection_key": None,
        "generate_key": False,
        "invalidate_keys": False,
        "wait": False,
        "wait_timeout": 300,
        "disable_warnings": False,
    }
    params.update(overrides)
    return params


def _module(check_mode=False, **overrides):
    module = Mock()
    module.exit_json = Mock(side_effect=SystemExit)
    module.fail_json = Mock(side_effect=SystemExit)
    module.params = _base_params(**overrides)
    module.check_mode = check_mode
    return module


def _error_message(response, default="Unknown error"):
    """What module_utils.common.get_error_message returns: the first error text."""
    if hasattr(response, "errors") and response.errors:
        errors = list(response.errors)
        if errors:
            return errors[0].message
    return default


def _response(status_code=200, items=None, error=None):
    if status_code != 200:
        # An ErrorResponse carries errors and has no items attribute
        response = Mock(spec=["status_code", "errors"])
        response.status_code = status_code
        response.errors = [Mock(message=error)] if error else []
        return response
    response = Mock()
    response.status_code = status_code
    response.items = items if items is not None else []
    response.errors = []
    return response


def _connection(status="CONNECTED"):
    connection = Mock()
    connection.local_realm = Mock()
    connection.local_realm.name = "finance"
    connection.remote_realm = Mock()
    connection.remote_realm.name = "finance-dr"
    connection.status = status
    return connection


def _key(secret="secret-key"):
    key = Mock()
    key.connection_key = secret
    key.created = 1735689600000
    key.expires = 1735696800000
    return key


def _array_connection():
    connection = Mock()
    connection.remote = Mock()
    connection.remote.name = "fb-dr"
    connection.status = "connected"
    return connection


def _blade(
    realm_exists=True,
    connections=None,
    remote_realm_visible=True,
    realm_error=REALM_MISSING,
    array_connections=None,
    realm_status=400,
):
    """A FlashBlade as an array administrator sees it, unless told otherwise.

    remote_realm_visible=False and array_connections=[] give what a
    realm-scoped administrator is shown before its realm is connected: GET
    /remote-realms by name answers 400 and GET /array-connections an empty list.
    """
    blade = Mock()
    if realm_exists:
        blade.get_realms.return_value = _response(items=[Mock()])
    else:
        blade.get_realms.return_value = _response(realm_status, error=realm_error)
    blade.get_realm_connections.return_value = _response(items=connections or [])
    if remote_realm_visible:
        blade.get_remote_realms.return_value = _response(items=[Mock()])
    else:
        blade.get_remote_realms.return_value = _response(
            400, error=REMOTE_REALM_MISSING
        )
    if array_connections is None:
        array_connections = [_array_connection()]
    blade.get_array_connections.return_value = _response(items=array_connections)
    return blade


@contextmanager
def _patched_main(module, blade, rest_version="2.30", remote_version=None):
    """Patch the module boundary: AnsibleModule, get_system and the REST gates."""
    if remote_version is None:
        version_kwargs = {"return_value": rest_version}
    else:
        version_kwargs = {"side_effect": [rest_version, remote_version]}
    with ExitStack() as stack:
        stack.enter_context(patch(MODULE + ".HAS_PYPURECLIENT", True))
        stack.enter_context(patch(MODULE + ".LooseVersion", _Version))
        stack.enter_context(patch(MODULE + ".AnsibleModule", return_value=module))
        stack.enter_context(patch(MODULE + ".get_system", return_value=blade))
        stack.enter_context(patch(MODULE + ".get_rest_api_version", **version_kwargs))
        stack.enter_context(
            patch(MODULE + ".get_error_message", side_effect=_error_message)
        )
        yield stack


def _run():
    try:
        main()
    except SystemExit:
        pass


class TestPurefbRealmConnection:
    """Test cases for purefb_realm_connection module"""

    # ---------------- helper-function unit tests ----------------

    def test_connection_to_dict_none(self):
        """connection_to_dict passes None through"""
        assert connection_to_dict(None) is None

    def test_connection_to_dict_reads_names_and_status(self):
        """connection_to_dict flattens the fixed references"""
        assert connection_to_dict(_connection("CONNECTING")) == {
            "local_realm": "finance",
            "remote_realm": "finance-dr",
            "status": "CONNECTING",
        }

    def test_get_connection_uses_pair_filter(self):
        """get_connection filters on both realm names and returns the match"""
        module = _module()
        connection = _connection()
        blade = Mock()
        blade.get_realm_connections.return_value = _response(items=[connection])

        assert get_connection(module, blade) is connection
        blade.get_realm_connections.assert_called_once_with(
            filter="local_realm.name='finance' and remote_realm.name='finance-dr'"
        )

    def test_get_connection_returns_none_when_empty(self):
        """get_connection returns None when the pair is not connected"""
        module = _module()
        blade = Mock()
        blade.get_realm_connections.return_value = _response(items=[])

        assert get_connection(module, blade) is None

    def test_get_connection_fails_on_api_error(self):
        """get_connection surfaces a failed GET"""
        module = _module()
        blade = Mock()
        blade.get_realm_connections.return_value = _response(status_code=400)

        try:
            get_connection(module, blade)
        except SystemExit:
            pass

        module.fail_json.assert_called_once()
        assert (
            "Failed to read realm connections" in module.fail_json.call_args[1]["msg"]
        )

    # ---------------- parameter validation ----------------

    def test_main_requires_sdk(self):
        """main fails when py-pure-client is missing"""
        module = _module()
        with patch(MODULE + ".HAS_PYPURECLIENT", False), patch(
            MODULE + ".AnsibleModule", return_value=module
        ):
            _run()

        assert "py-pure-client sdk is required" in module.fail_json.call_args[1]["msg"]

    def test_main_key_operation_rejects_remote_realm(self):
        """generate_key cannot be combined with remote_realm"""
        module = _module(generate_key=True)
        blade = _blade()
        with _patched_main(module, blade) as stack:
            mock_get_system = stack.enter_context(patch(MODULE + ".get_system"))
            _run()

        mock_get_system.assert_not_called()
        assert "local realm only" in module.fail_json.call_args[1]["msg"]

    def test_main_connection_requires_remote_realm(self):
        """Managing a connection without remote_realm fails before any API call"""
        module = _module(remote_realm=None)
        blade = _blade()
        with _patched_main(module, blade) as stack:
            mock_get_system = stack.enter_context(patch(MODULE + ".get_system"))
            _run()

        mock_get_system.assert_not_called()
        assert "remote_realm is required" in module.fail_json.call_args[1]["msg"]

    def test_main_api_version_too_old(self):
        """The local REST gate fails below 2.25 before any read or write"""
        module = _module()
        blade = _blade()
        with _patched_main(module, blade, rest_version="2.24"):
            _run()

        module.fail_json.assert_called_once()
        assert "Purity//FB 4.8.0" in module.fail_json.call_args[1]["msg"]
        blade.get_realms.assert_not_called()
        blade.get_realm_connections.assert_not_called()

    def test_main_missing_realm_fails_for_present(self):
        """A missing local realm fails state=present"""
        module = _module()
        blade = _blade(realm_exists=False)
        with _patched_main(module, blade):
            _run()

        blade.get_realms.assert_called_once_with(destroyed=False, names=["finance"])
        assert module.fail_json.call_args[1]["msg"] == (
            "Realm finance is not available. Error: Realm does not exist."
        )
        blade.get_realm_connections.assert_not_called()

    def test_main_missing_realm_is_noop_for_absent(self):
        """A missing local realm means no connection, so state=absent is a no-op"""
        module = _module(state="absent")
        blade = _blade(realm_exists=False)
        with _patched_main(module, blade):
            _run()

        module.exit_json.assert_called_once_with(changed=False, connection=None)
        blade.delete_realm_connections.assert_not_called()

    def test_main_missing_realm_fails_for_generate_key(self):
        """A missing local realm fails a key operation"""
        module = _module(remote_realm=None, generate_key=True)
        blade = _blade(realm_exists=False)
        with _patched_main(module, blade):
            _run()

        assert module.fail_json.call_args[1]["msg"] == (
            "Realm finance is not available. Error: Realm does not exist."
        )
        blade.post_realm_connections_connection_key.assert_not_called()

    # ---------------- generate_key ----------------

    def test_main_generate_key(self):
        """generate_key POSTs a key for the local realm and returns it once"""
        module = _module(remote_realm=None, generate_key=True)
        blade = _blade()
        blade.post_realm_connections_connection_key.return_value = _response(
            items=[_key()]
        )
        with _patched_main(module, blade):
            _run()

        blade.post_realm_connections_connection_key.assert_called_once_with(
            realm_names=["finance"]
        )
        module.exit_json.assert_called_once_with(
            changed=True,
            key={
                "connection_key": "secret-key",
                "created": 1735689600000,
                "expires": 1735696800000,
                "realm": "finance",
            },
        )

    def test_main_generate_key_check_mode(self):
        """generate_key in check mode reports a change without generating a key"""
        module = _module(check_mode=True, remote_realm=None, generate_key=True)
        blade = _blade()
        with _patched_main(module, blade):
            _run()

        blade.post_realm_connections_connection_key.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True, key=None)

    def test_main_generate_key_api_error(self):
        """generate_key surfaces a failed POST"""
        module = _module(remote_realm=None, generate_key=True)
        blade = _blade()
        blade.post_realm_connections_connection_key.return_value = _response(
            status_code=400
        )
        with _patched_main(module, blade):
            _run()

        assert (
            "Failed to generate a connection key for realm finance"
            in module.fail_json.call_args[1]["msg"]
        )

    # ---------------- invalidate_keys ----------------

    def test_main_invalidate_keys(self):
        """invalidate_keys DELETEs when keys are outstanding"""
        module = _module(remote_realm=None, invalidate_keys=True)
        blade = _blade()
        blade.get_realm_connections_connection_key.return_value = _response(
            items=[_key("a"), _key("b")]
        )
        blade.delete_realm_connections_connection_key.return_value = _response()
        with _patched_main(module, blade):
            _run()

        blade.get_realm_connections_connection_key.assert_called_once_with(
            realm_names=["finance"]
        )
        blade.delete_realm_connections_connection_key.assert_called_once_with(
            realm_names=["finance"]
        )
        module.exit_json.assert_called_once_with(changed=True, keys_invalidated=2)

    def test_main_invalidate_keys_none_outstanding(self):
        """invalidate_keys is a no-op when the realm has no keys"""
        module = _module(remote_realm=None, invalidate_keys=True)
        blade = _blade()
        blade.get_realm_connections_connection_key.return_value = _response(items=[])
        with _patched_main(module, blade):
            _run()

        blade.delete_realm_connections_connection_key.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False, keys_invalidated=0)

    def test_main_invalidate_keys_check_mode(self):
        """invalidate_keys in check mode reports the change without a DELETE"""
        module = _module(check_mode=True, remote_realm=None, invalidate_keys=True)
        blade = _blade()
        blade.get_realm_connections_connection_key.return_value = _response(
            items=[_key()]
        )
        with _patched_main(module, blade):
            _run()

        blade.delete_realm_connections_connection_key.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True, keys_invalidated=1)

    def test_main_invalidate_keys_list_error(self):
        """invalidate_keys surfaces a failed key listing"""
        module = _module(remote_realm=None, invalidate_keys=True)
        blade = _blade()
        blade.get_realm_connections_connection_key.return_value = _response(
            status_code=400
        )
        with _patched_main(module, blade):
            _run()

        blade.delete_realm_connections_connection_key.assert_not_called()
        assert (
            "Failed to list connection keys for realm finance"
            in module.fail_json.call_args[1]["msg"]
        )

    def test_main_invalidate_keys_delete_error(self):
        """invalidate_keys surfaces a failed DELETE"""
        module = _module(remote_realm=None, invalidate_keys=True)
        blade = _blade()
        blade.get_realm_connections_connection_key.return_value = _response(
            items=[_key()]
        )
        blade.delete_realm_connections_connection_key.return_value = _response(
            status_code=400
        )
        with _patched_main(module, blade):
            _run()

        assert (
            "Failed to invalidate connection keys for realm finance"
            in module.fail_json.call_args[1]["msg"]
        )

    # ---------------- state=present ----------------

    def test_main_create_with_target_api(self):
        """Create generates the key on the remote and consumes it locally"""
        module = _module(target_url="10.0.0.2", target_api="T-remote")
        blade = _blade()
        blade.post_realm_connections.return_value = _response(
            items=[_connection("CONNECTING")]
        )
        remote = Mock()
        remote.post_realm_connections_connection_key.return_value = _response(
            items=[_key("remote-key")]
        )
        with _patched_main(module, blade, remote_version="2.25") as stack:
            mock_client = stack.enter_context(
                patch(MODULE + ".Client", return_value=remote)
            )
            mock_post = stack.enter_context(patch(MODULE + ".RealmConnectionPost"))
            _run()

        blade.get_remote_realms.assert_not_called()
        blade.get_array_connections.assert_not_called()
        module.warn.assert_not_called()
        mock_client.assert_called_once_with(
            target="10.0.0.2", api_token="T-remote", user_agent=ANY
        )
        remote.post_realm_connections_connection_key.assert_called_once_with(
            realm_names=["finance-dr"]
        )
        mock_post.assert_called_once_with(connection_key="remote-key")
        blade.post_realm_connections.assert_called_once_with(
            realm_connection_post=mock_post.return_value,
            local_realm_names=["finance"],
            remote_realm_names=["finance-dr"],
        )
        module.exit_json.assert_called_once_with(
            changed=True,
            connection={
                "local_realm": "finance",
                "remote_realm": "finance-dr",
                "status": "CONNECTING",
            },
        )

    def test_main_create_with_connection_key(self):
        """Create with an out-of-band key never contacts a remote FlashBlade"""
        module = _module(connection_key="oob-key")
        blade = _blade()
        blade.post_realm_connections.return_value = _response(items=[_connection()])
        with _patched_main(module, blade) as stack:
            mock_client = stack.enter_context(patch(MODULE + ".Client"))
            mock_post = stack.enter_context(patch(MODULE + ".RealmConnectionPost"))
            _run()

        mock_client.assert_not_called()
        mock_post.assert_called_once_with(connection_key="oob-key")
        blade.post_realm_connections.assert_called_once()
        blade.get_remote_realms.assert_not_called()
        blade.get_array_connections.assert_not_called()
        module.warn.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True
        assert module.exit_json.call_args[1]["connection"]["status"] == "CONNECTED"

    def test_main_create_check_mode_generates_no_key(self):
        """Check mode validates the remote but generates and consumes nothing"""
        module = _module(check_mode=True, target_url="10.0.0.2", target_api="T-remote")
        blade = _blade()
        remote = Mock()
        with _patched_main(module, blade, remote_version="2.30") as stack:
            mock_client = stack.enter_context(
                patch(MODULE + ".Client", return_value=remote)
            )
            _run()

        mock_client.assert_called_once()
        remote.post_realm_connections_connection_key.assert_not_called()
        blade.post_realm_connections.assert_not_called()
        blade.get_remote_realms.assert_called_once_with(names=["finance-dr"])
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True, connection=None)

    def test_main_create_without_key_source_fails(self):
        """Create needs either target_api or connection_key"""
        module = _module()
        blade = _blade()
        with _patched_main(module, blade):
            _run()

        blade.get_remote_realms.assert_not_called()
        blade.post_realm_connections.assert_not_called()
        assert (
            "Either target_url and target_api, or connection_key"
            in module.fail_json.call_args[1]["msg"]
        )

    def test_main_create_remote_version_too_old(self):
        """Create fails when the remote FlashBlade is below REST 2.25"""
        module = _module(target_url="10.0.0.2", target_api="T-remote")
        blade = _blade()
        remote = Mock()
        with _patched_main(module, blade, remote_version="2.24") as stack:
            stack.enter_context(patch(MODULE + ".Client", return_value=remote))
            _run()

        remote.post_realm_connections_connection_key.assert_not_called()
        blade.post_realm_connections.assert_not_called()
        assert (
            "Remote FlashBlade 10.0.0.2 does not support realm connections"
            in module.fail_json.call_args[1]["msg"]
        )

    def test_main_create_remote_versions_read_fails(self):
        """A failed read of the remote REST versions fails the task, in check mode too"""
        reasons = [
            ValueError(
                "Failed to read the REST API versions of the FlashBlade. "
                "Error: Service unavailable."
            ),
            Exception("PureError: Server is busy"),
        ]
        for reason in reasons:
            for check_mode in (True, False):
                module = _module(
                    check_mode=check_mode, target_url="10.0.0.2", target_api="T-remote"
                )
                blade = _blade()
                remote = Mock()
                with _patched_main(module, blade, remote_version=reason) as stack:
                    stack.enter_context(patch(MODULE + ".Client", return_value=remote))
                    _run()

                module.fail_json.assert_called_once()
                assert module.fail_json.call_args[1]["msg"] == (
                    "Failed to read the REST API version of remote FlashBlade "
                    "10.0.0.2. Error: {0}".format(reason)
                )
                module.exit_json.assert_not_called()
                remote.post_realm_connections_connection_key.assert_not_called()
                blade.post_realm_connections.assert_not_called()

    def test_main_create_remote_login_failure(self):
        """Create fails cleanly when the remote FlashBlade cannot be reached"""
        module = _module(target_url="10.0.0.2", target_api="T-remote")
        blade = _blade()
        with _patched_main(module, blade) as stack:
            stack.enter_context(
                patch(MODULE + ".Client", side_effect=Exception("unreachable"))
            )
            _run()

        blade.post_realm_connections.assert_not_called()
        assert (
            "Failed to connect to remote FlashBlade 10.0.0.2"
            in module.fail_json.call_args[1]["msg"]
        )

    def test_main_create_remote_key_failure(self):
        """Create surfaces a failed key generation on the remote"""
        module = _module(target_url="10.0.0.2", target_api="T-remote")
        blade = _blade()
        remote = Mock()
        remote.post_realm_connections_connection_key.return_value = _response(
            status_code=400
        )
        with _patched_main(module, blade, remote_version="2.30") as stack:
            stack.enter_context(patch(MODULE + ".Client", return_value=remote))
            _run()

        blade.post_realm_connections.assert_not_called()
        assert (
            "Failed to generate a connection key for remote realm finance-dr"
            in module.fail_json.call_args[1]["msg"]
        )

    def test_main_create_api_error(self):
        """Create surfaces a failed local POST"""
        module = _module(connection_key="oob-key")
        blade = _blade()
        blade.post_realm_connections.return_value = _response(status_code=400)
        with _patched_main(module, blade) as stack:
            stack.enter_context(patch(MODULE + ".RealmConnectionPost"))
            _run()

        msg = module.fail_json.call_args[1]["msg"]
        assert "Failed to connect realm finance to remote realm finance-dr" in msg
        assert "remains outstanding" not in msg
        assert "purefb_connect" not in msg

    def test_main_create_api_error_after_remote_key_names_outstanding_key(self):
        """A failed local POST after generating the remote key says the key is left"""
        module = _module(target_url="10.0.0.2", target_api="T-remote")
        blade = _blade()
        blade.post_realm_connections.return_value = _response(status_code=400)
        remote = Mock()
        remote.post_realm_connections_connection_key.return_value = _response(
            items=[_key("remote-key")]
        )
        with _patched_main(module, blade, remote_version="2.25") as stack:
            stack.enter_context(patch(MODULE + ".Client", return_value=remote))
            stack.enter_context(patch(MODULE + ".RealmConnectionPost"))
            _run()

        remote.post_realm_connections_connection_key.assert_called_once_with(
            realm_names=["finance-dr"]
        )
        remote.delete_realm_connections_connection_key.assert_not_called()
        msg = module.fail_json.call_args[1]["msg"]
        assert "Failed to connect realm finance to remote realm finance-dr" in msg
        assert "remote realm finance-dr on 10.0.0.2 remains outstanding" in msg
        assert "invalidate_keys" in msg

    def test_main_create_with_wait(self):
        """Create with wait polls until the connection reports CONNECTED"""
        module = _module(connection_key="oob-key", wait=True)
        blade = _blade()
        blade.get_realm_connections.side_effect = [
            _response(items=[]),
            _response(items=[_connection("CONNECTING")]),
            _response(items=[_connection("CONNECTED")]),
        ]
        blade.post_realm_connections.return_value = _response(
            items=[_connection("CONNECTING")]
        )
        with _patched_main(module, blade) as stack:
            stack.enter_context(patch(MODULE + ".RealmConnectionPost"))
            mock_time = stack.enter_context(patch(MODULE + ".time"))
            mock_time.time.side_effect = [0, 1]
            _run()

        assert blade.get_realm_connections.call_count == 3
        mock_time.sleep.assert_called_once_with(5)
        module.exit_json.assert_called_once_with(
            changed=True,
            connection={
                "local_realm": "finance",
                "remote_realm": "finance-dr",
                "status": "CONNECTED",
            },
        )

    def test_main_create_wait_timeout_fails_with_changed(self):
        """A wait timeout fails but still reports the connection as created"""
        module = _module(connection_key="oob-key", wait=True, wait_timeout=30)
        blade = _blade()
        blade.get_realm_connections.side_effect = [
            _response(items=[]),
            _response(items=[_connection("CONNECTING")]),
        ]
        blade.post_realm_connections.return_value = _response(
            items=[_connection("CONNECTING")]
        )
        with _patched_main(module, blade) as stack:
            stack.enter_context(patch(MODULE + ".RealmConnectionPost"))
            mock_time = stack.enter_context(patch(MODULE + ".time"))
            mock_time.time.side_effect = [0, 1000]
            _run()

        mock_time.sleep.assert_not_called()
        module.fail_json.assert_called_once()
        call_kwargs = module.fail_json.call_args[1]
        assert "did not reach CONNECTED within 30 seconds" in call_kwargs["msg"]
        assert "Last status: CONNECTING" in call_kwargs["msg"]
        assert call_kwargs["changed"] is True
        assert call_kwargs["connection"]["status"] == "CONNECTING"

    def test_main_present_existing_is_noop(self):
        """An existing pair is reported and never re-created, whatever its status"""
        module = _module(connection_key="oob-key")
        blade = _blade(connections=[_connection("DISCONNECTED")])
        with _patched_main(module, blade) as stack:
            mock_client = stack.enter_context(patch(MODULE + ".Client"))
            _run()

        mock_client.assert_not_called()
        blade.get_remote_realms.assert_not_called()
        blade.post_realm_connections.assert_not_called()
        module.exit_json.assert_called_once_with(
            changed=False,
            connection={
                "local_realm": "finance",
                "remote_realm": "finance-dr",
                "status": "DISCONNECTED",
            },
        )

    def test_main_present_existing_with_wait_polls_until_connected(self):
        """wait on an existing CONNECTING pair polls without reporting a change"""
        module = _module(wait=True)
        blade = _blade()
        blade.get_realm_connections.side_effect = [
            _response(items=[_connection("CONNECTING")]),
            _response(items=[_connection("CONNECTED")]),
        ]
        with _patched_main(module, blade) as stack:
            mock_time = stack.enter_context(patch(MODULE + ".time"))
            mock_time.time.side_effect = [0]
            _run()

        blade.post_realm_connections.assert_not_called()
        module.exit_json.assert_called_once_with(
            changed=False,
            connection={
                "local_realm": "finance",
                "remote_realm": "finance-dr",
                "status": "CONNECTED",
            },
        )

    # ---------------- state=absent ----------------

    def test_main_delete(self):
        """state=absent disconnects an existing pair"""
        module = _module(state="absent")
        blade = _blade(connections=[_connection()])
        blade.delete_realm_connections.return_value = _response()
        with _patched_main(module, blade):
            _run()

        blade.delete_realm_connections.assert_called_once_with(
            local_realm_names=["finance"], remote_realm_names=["finance-dr"]
        )
        module.exit_json.assert_called_once_with(changed=True, connection=None)

    def test_main_delete_check_mode(self):
        """state=absent in check mode reports the change without a DELETE"""
        module = _module(check_mode=True, state="absent")
        blade = _blade(connections=[_connection()])
        with _patched_main(module, blade):
            _run()

        blade.delete_realm_connections.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True, connection=None)

    def test_main_delete_absent_is_noop(self):
        """state=absent on a missing pair is a no-op"""
        module = _module(state="absent")
        blade = _blade()
        with _patched_main(module, blade):
            _run()

        blade.delete_realm_connections.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False, connection=None)

    def test_main_delete_api_error(self):
        """state=absent surfaces a failed DELETE"""
        module = _module(state="absent")
        blade = _blade(connections=[_connection()])
        blade.delete_realm_connections.return_value = _response(status_code=400)
        with _patched_main(module, blade):
            _run()

        assert (
            "Failed to disconnect realm finance from remote realm finance-dr"
            in module.fail_json.call_args[1]["msg"]
        )

    # ---------------- remote realm not listed: the FlashBlade decides ----------------

    def test_main_create_unlisted_remote_realm_is_sent_to_the_array(self):
        """A remote realm the user is not shown no longer stops the POST

        The blade answers what a realm-scoped administrator is shown on
        Purity//FB 4.8.8 before its realm is connected: no remote realm and no
        array connection. The successful POST is what the design documents
        describe for the right name and key; it has not been seen on an array.
        """
        module = _module(connection_key="oob-key")
        blade = _blade(remote_realm_visible=False, array_connections=[])
        blade.post_realm_connections.return_value = _response(
            items=[_connection("CONNECTING")]
        )
        with _patched_main(module, blade) as stack:
            mock_post = stack.enter_context(patch(MODULE + ".RealmConnectionPost"))
            _run()

        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        blade.get_remote_realms.assert_not_called()
        blade.get_array_connections.assert_not_called()
        mock_post.assert_called_once_with(connection_key="oob-key")
        blade.post_realm_connections.assert_called_once_with(
            realm_connection_post=mock_post.return_value,
            local_realm_names=["finance"],
            remote_realm_names=["finance-dr"],
        )
        module.exit_json.assert_called_once_with(
            changed=True,
            connection={
                "local_realm": "finance",
                "remote_realm": "finance-dr",
                "status": "CONNECTING",
            },
        )

    def test_main_create_relays_the_array_refusal(self):
        """The FlashBlade's refusal is reported as it is when arrays are connected"""
        module = _module(connection_key="not-a-key")
        blade = _blade(remote_realm_visible=False)
        blade.post_realm_connections.return_value = _response(
            400, error=NO_MATCHING_KEY
        )
        with _patched_main(module, blade) as stack:
            stack.enter_context(patch(MODULE + ".RealmConnectionPost"))
            _run()

        blade.get_remote_realms.assert_not_called()
        blade.post_realm_connections.assert_called_once()
        blade.get_array_connections.assert_called_once_with()
        module.fail_json.assert_called_once_with(
            msg=(
                "Failed to connect realm finance to remote realm finance-dr. "
                "Error: Cannot find any connection that matches realm and key"
            )
        )

    def test_main_create_refusal_hints_purefb_connect_without_array_connection(self):
        """The purefb_connect hint is added only when no array connection is listed"""
        module = _module(connection_key="not-a-key")
        blade = _blade(remote_realm_visible=False, array_connections=[])
        blade.post_realm_connections.return_value = _response(
            400, error=NO_MATCHING_KEY
        )
        with _patched_main(module, blade) as stack:
            stack.enter_context(patch(MODULE + ".RealmConnectionPost"))
            _run()

        blade.post_realm_connections.assert_called_once()
        module.fail_json.assert_called_once_with(
            msg=(
                "Failed to connect realm finance to remote realm finance-dr. "
                "Error: Cannot find any connection that matches realm and key. "
                "No array connection is visible to this user: if the "
                "FlashBlades are not connected yet, connect them first with "
                "purefb_connect."
            )
        )

    def test_main_create_refusal_without_hint_when_array_connections_unreadable(self):
        """No hint when the user may not list array connections

        The refusal text is the FlashBlade's usual one for a read outside the
        user's scope; it has not been seen on this endpoint.
        """
        module = _module(connection_key="not-a-key")
        blade = _blade(remote_realm_visible=False)
        blade.post_realm_connections.return_value = _response(
            400, error=NO_MATCHING_KEY
        )
        blade.get_array_connections.return_value = _response(
            400, error="Operation not permitted."
        )
        with _patched_main(module, blade) as stack:
            stack.enter_context(patch(MODULE + ".RealmConnectionPost"))
            _run()

        msg = module.fail_json.call_args[1]["msg"]
        assert msg.endswith("Error: " + NO_MATCHING_KEY)
        assert "purefb_connect" not in msg

    def test_main_create_refusal_survives_a_failed_array_connection_read(self):
        """A transport error while looking for the hint never hides the refusal"""
        module = _module(connection_key="not-a-key")
        blade = _blade(remote_realm_visible=False)
        blade.post_realm_connections.return_value = _response(
            400, error=NO_MATCHING_KEY
        )
        blade.get_array_connections.side_effect = Exception("connection reset")
        with _patched_main(module, blade) as stack:
            stack.enter_context(patch(MODULE + ".RealmConnectionPost"))
            _run()

        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert msg.endswith("Error: " + NO_MATCHING_KEY)
        assert "purefb_connect" not in msg

    def test_main_create_refusal_after_remote_key_keeps_hint_and_key_note(self):
        """With target_api the key is generated first, so both notes follow"""
        module = _module(target_url="10.0.0.2", target_api="T-remote")
        blade = _blade(remote_realm_visible=False, array_connections=[])
        blade.post_realm_connections.return_value = _response(
            400, error=NO_MATCHING_KEY
        )
        remote = Mock()
        remote.post_realm_connections_connection_key.return_value = _response(
            items=[_key("remote-key")]
        )
        with _patched_main(module, blade, remote_version="2.25") as stack:
            stack.enter_context(patch(MODULE + ".Client", return_value=remote))
            stack.enter_context(patch(MODULE + ".RealmConnectionPost"))
            _run()

        blade.get_remote_realms.assert_not_called()
        remote.post_realm_connections_connection_key.assert_called_once_with(
            realm_names=["finance-dr"]
        )
        remote.delete_realm_connections_connection_key.assert_not_called()
        msg = module.fail_json.call_args[1]["msg"]
        assert "Error: " + NO_MATCHING_KEY + ". No array connection is visible" in msg
        assert msg.endswith(
            "purefb_connect. The connection key generated for remote realm "
            "finance-dr on 10.0.0.2 remains outstanding there until it expires "
            "or is invalidated with invalidate_keys."
        )

    def test_main_create_check_mode_unlisted_remote_realm_warns_and_changes(self):
        """Check mode no longer fails on a remote realm the user is not shown"""
        module = _module(check_mode=True, connection_key="oob-key")
        blade = _blade(remote_realm_visible=False, array_connections=[])
        with _patched_main(module, blade):
            _run()

        module.fail_json.assert_not_called()
        blade.get_remote_realms.assert_called_once_with(names=["finance-dr"])
        module.warn.assert_called_once()
        assert "Remote realm finance-dr is not listed" in module.warn.call_args[0][0]
        blade.post_realm_connections.assert_not_called()
        blade.get_array_connections.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True, connection=None)

    def test_main_create_check_mode_listed_remote_realm_does_not_warn(self):
        """Check mode stays silent when the remote realm is listed"""
        module = _module(check_mode=True, connection_key="oob-key")
        blade = _blade()
        with _patched_main(module, blade):
            _run()

        module.fail_json.assert_not_called()
        blade.get_remote_realms.assert_called_once_with(names=["finance-dr"])
        module.warn.assert_not_called()
        blade.post_realm_connections.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True, connection=None)

    def test_main_create_check_mode_unlisted_with_target_api_generates_no_key(self):
        """Check mode with target_api still validates the remote and writes nothing"""
        module = _module(check_mode=True, target_url="10.0.0.2", target_api="T-remote")
        blade = _blade(remote_realm_visible=False, array_connections=[])
        remote = Mock()
        with _patched_main(module, blade, remote_version="2.30") as stack:
            mock_client = stack.enter_context(
                patch(MODULE + ".Client", return_value=remote)
            )
            _run()

        mock_client.assert_called_once()
        remote.post_realm_connections_connection_key.assert_not_called()
        blade.post_realm_connections.assert_not_called()
        module.fail_json.assert_not_called()
        module.warn.assert_called_once()
        module.exit_json.assert_called_once_with(changed=True, connection=None)

    # ---------------- destroyed local realm ----------------

    def test_main_destroyed_realm_fails_generate_key_with_recover_hint(self):
        """A destroyed realm is reported as destroyed, with the way out"""
        module = _module(remote_realm=None, generate_key=True)
        blade = _blade(realm_exists=False, realm_error=REALM_DESTROYED)
        with _patched_main(module, blade):
            _run()

        blade.get_realms.assert_called_once_with(destroyed=False, names=["finance"])
        blade.post_realm_connections_connection_key.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg=(
                "Realm finance is not available. Error: Realm has been "
                "destroyed. Recover it with purefb_realm before managing its "
                "realm connections or connection keys."
            )
        )

    def test_main_destroyed_realm_fails_generate_key_in_check_mode(self):
        """Check mode reports the destroyed realm instead of a change"""
        module = _module(check_mode=True, remote_realm=None, generate_key=True)
        blade = _blade(realm_exists=False, realm_error=REALM_DESTROYED)
        with _patched_main(module, blade):
            _run()

        module.exit_json.assert_not_called()
        msg = module.fail_json.call_args[1]["msg"]
        assert "Realm has been destroyed." in msg
        assert "purefb_realm" in msg

    def test_main_destroyed_realm_fails_invalidate_keys_with_recover_hint(self):
        """invalidate_keys on a destroyed realm names the cause before any read"""
        module = _module(remote_realm=None, invalidate_keys=True)
        blade = _blade(realm_exists=False, realm_error=REALM_DESTROYED)
        with _patched_main(module, blade):
            _run()

        blade.get_realm_connections_connection_key.assert_not_called()
        blade.delete_realm_connections_connection_key.assert_not_called()
        msg = module.fail_json.call_args[1]["msg"]
        assert "Realm has been destroyed." in msg
        assert "Recover it with purefb_realm" in msg
        assert "does not exist" not in msg

    def test_main_destroyed_realm_fails_present_with_recover_hint(self):
        """state=present on a destroyed realm names the cause before any write"""
        module = _module(connection_key="oob-key")
        blade = _blade(realm_exists=False, realm_error=REALM_DESTROYED)
        with _patched_main(module, blade):
            _run()

        blade.get_realm_connections.assert_not_called()
        blade.post_realm_connections.assert_not_called()
        msg = module.fail_json.call_args[1]["msg"]
        assert "Realm has been destroyed." in msg
        assert "Recover it with purefb_realm" in msg
        assert "does not exist" not in msg

    def test_main_destroyed_realm_is_noop_for_absent(self):
        """state=absent on a destroyed realm stays a no-op"""
        module = _module(state="absent")
        blade = _blade(realm_exists=False, realm_error=REALM_DESTROYED)
        with _patched_main(module, blade):
            _run()

        module.fail_json.assert_not_called()
        blade.delete_realm_connections.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False, connection=None)

    def test_main_missing_realm_has_no_recover_hint(self):
        """A realm that does not exist, or is outside the user's scope, gets no hint"""
        module = _module(remote_realm=None, generate_key=True)
        blade = _blade(realm_exists=False)
        with _patched_main(module, blade):
            _run()

        blade.post_realm_connections_connection_key.assert_not_called()
        msg = module.fail_json.call_args[1]["msg"]
        assert "does not exist" in msg
        assert "purefb_realm" not in msg

    def test_main_unreadable_realm_relays_the_array_error(self):
        """Any other failed lookup is reported with the FlashBlade's own words

        The text stands for any answer other than the two seen on this lookup.
        """
        module = _module(remote_realm=None, generate_key=True)
        blade = _blade(realm_exists=False, realm_error="Operation not permitted.")
        with _patched_main(module, blade):
            _run()

        blade.post_realm_connections_connection_key.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg="Realm finance is not available. Error: Operation not permitted."
        )

    # ---------------- state=absent when the realm lookup itself fails ----------------

    def test_main_absent_fails_when_the_realm_lookup_gets_no_answer(self):
        """state=absent is not reported as unchanged when the lookup itself fails

        The text is what the SDK reports for an error body that is not JSON;
        with the status it stands for any server-side failure. It was not
        taken from an array.
        """
        module = _module(state="absent")
        blade = _blade(realm_exists=False, realm_status=503, realm_error=NO_JSON_BODY)
        with _patched_main(module, blade):
            _run()

        module.exit_json.assert_not_called()
        blade.get_realm_connections.assert_not_called()
        blade.delete_realm_connections.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg="Realm finance is not available. Error: Response is not a valid JSON"
        )

    def test_main_absent_check_mode_fails_when_the_realm_lookup_gets_no_answer(self):
        """Check mode reports the failed lookup like the real run"""
        module = _module(check_mode=True, state="absent")
        blade = _blade(realm_exists=False, realm_status=503, realm_error=NO_JSON_BODY)
        with _patched_main(module, blade):
            _run()

        module.exit_json.assert_not_called()
        blade.delete_realm_connections.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg="Realm finance is not available. Error: Response is not a valid JSON"
        )

    def test_main_absent_failed_lookup_without_error_text(self):
        """A failed lookup that carries no error text still stops state=absent"""
        module = _module(state="absent")
        blade = _blade(realm_exists=False, realm_status=500, realm_error=None)
        with _patched_main(module, blade):
            _run()

        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg="Realm finance is not available. Error: Unknown error"
        )

    def test_main_absent_is_noop_for_a_404_realm_lookup(self):
        """A 404 for the realm says by its status that the realm is not there

        Purity//FB 4.8.8 answers 400 for a missing realm, where the text
        decides. 404 is accepted in case another version answers it; neither
        the status nor the text used here has been seen on an array.
        """
        module = _module(state="absent")
        blade = _blade(realm_exists=False, realm_status=404, realm_error="Not found.")
        with _patched_main(module, blade):
            _run()

        module.fail_json.assert_not_called()
        blade.delete_realm_connections.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False, connection=None)

    def test_main_absent_is_noop_when_only_the_text_says_the_realm_is_missing(self):
        """The FlashBlade's words keep state=absent a no-op whatever the status

        A missing realm with a status other than 400 or 404 has not been seen
        on an array; the no-op must not depend on the status alone.
        """
        module = _module(state="absent")
        blade = _blade(realm_exists=False, realm_status=403)
        with _patched_main(module, blade):
            _run()

        module.fail_json.assert_not_called()
        blade.delete_realm_connections.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False, connection=None)

    def test_main_absent_is_noop_when_only_the_text_says_the_realm_is_destroyed(self):
        """A destroyed realm keeps state=absent a no-op whatever the status

        The status is made up; the FlashBlade answered 400 for a destroyed realm.
        """
        module = _module(state="absent")
        blade = _blade(
            realm_exists=False, realm_status=409, realm_error=REALM_DESTROYED
        )
        with _patched_main(module, blade):
            _run()

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False, connection=None)

    def test_main_absent_fails_on_a_refusal_that_is_not_about_the_realm(self):
        """A status and a text that say nothing about the realm stop state=absent

        The text is the FlashBlade's usual refusal; it has not been seen with
        this status on the realm lookup.
        """
        module = _module(state="absent")
        blade = _blade(
            realm_exists=False,
            realm_status=403,
            realm_error="Operation not permitted.",
        )
        with _patched_main(module, blade):
            _run()

        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg="Realm finance is not available. Error: Operation not permitted."
        )

    def test_main_absent_fails_on_a_refused_realm_lookup(self):
        """A refused lookup stops state=absent although its status is 400

        Purity//FB 4.8.8 answers 400 with this text to a user whose role may
        not read realms: the status it also answers for a missing realm. Such
        a user may still be allowed to read and delete realm connections.
        """
        module = _module(state="absent")
        blade = _blade(realm_exists=False, realm_error=REALM_READ_REFUSED)
        with _patched_main(module, blade):
            _run()

        module.exit_json.assert_not_called()
        blade.get_realm_connections.assert_not_called()
        blade.delete_realm_connections.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg="Realm finance is not available. Error: " + REALM_READ_REFUSED
        )

    def test_main_absent_check_mode_fails_on_a_refused_realm_lookup(self):
        """Check mode reports the refused lookup like the real run"""
        module = _module(check_mode=True, state="absent")
        blade = _blade(realm_exists=False, realm_error=REALM_READ_REFUSED)
        with _patched_main(module, blade):
            _run()

        module.exit_json.assert_not_called()
        blade.get_realm_connections.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg="Realm finance is not available. Error: " + REALM_READ_REFUSED
        )

    def test_main_refused_realm_lookup_has_no_recover_hint(self):
        """A refused lookup is relayed for a key operation, without the purefb_realm hint"""
        module = _module(remote_realm=None, invalidate_keys=True)
        blade = _blade(realm_exists=False, realm_error=REALM_READ_REFUSED)
        with _patched_main(module, blade):
            _run()

        blade.get_realm_connections_connection_key.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg="Realm finance is not available. Error: " + REALM_READ_REFUSED
        )

    def test_realm_not_there_reads_the_text_of_a_400(self):
        """Status 400 alone says nothing: the FlashBlade's text decides"""
        assert _realm_not_there(400, REALM_MISSING)
        assert _realm_not_there(400, REALM_DESTROYED)
        assert not _realm_not_there(400, REALM_READ_REFUSED)
        assert not _realm_not_there(400, "Unknown error")
        assert _realm_not_there(404, "Not found.")
        assert not _realm_not_there(503, NO_JSON_BODY)

    # ---------------- realm-qualified values ----------------

    def test_main_realm_qualified_realm_is_reported_as_missing(self):
        """A realm::name value is looked up as given; no such realm can exist"""
        module = _module(realm="tenant::finance", remote_realm=None, generate_key=True)
        blade = _blade(realm_exists=False)
        with _patched_main(module, blade):
            _run()

        blade.get_realms.assert_called_once_with(
            destroyed=False, names=["tenant::finance"]
        )
        blade.post_realm_connections_connection_key.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg="Realm tenant::finance is not available. Error: Realm does not exist."
        )

    def test_main_realm_qualified_realm_is_noop_for_absent(self):
        """state=absent with a realm::name value has nothing to disconnect"""
        module = _module(realm="tenant::finance", state="absent")
        blade = _blade(realm_exists=False)
        with _patched_main(module, blade):
            _run()

        module.fail_json.assert_not_called()
        blade.delete_realm_connections.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False, connection=None)

    def test_main_realm_qualified_remote_realm_is_sent_as_given(self):
        """A realm::name remote realm is passed through; the FlashBlade answers

        The refusal text is the one seen for an unknown plain remote realm; a
        qualified remote realm has not been posted to an array.
        """
        module = _module(remote_realm="tenant::finance-dr", connection_key="not-a-key")
        blade = _blade(remote_realm_visible=False)
        blade.post_realm_connections.return_value = _response(
            400, error=NO_MATCHING_KEY
        )
        with _patched_main(module, blade) as stack:
            mock_post = stack.enter_context(patch(MODULE + ".RealmConnectionPost"))
            _run()

        blade.get_realm_connections.assert_called_once_with(
            filter="local_realm.name='finance' and remote_realm.name='tenant::finance-dr'"
        )
        blade.post_realm_connections.assert_called_once_with(
            realm_connection_post=mock_post.return_value,
            local_realm_names=["finance"],
            remote_realm_names=["tenant::finance-dr"],
        )
        msg = module.fail_json.call_args[1]["msg"]
        assert "to remote realm tenant::finance-dr. Error: " + NO_MATCHING_KEY in msg


REALM_NO_MATCH = "Realm was not found."
BAD_PARAMETER = "Missing or invalid parameter."
ERR_SYNTAX = "Syntax error in query."
ERR_INVALID_VALUE = "{0} is an invalid value for the specified attribute."
PAIR_TERM = r"(local_realm|remote_realm)\.name='([^']*)'"
PAIR_FILTER = re.compile("^{0}( and {0})*$".format(PAIR_TERM))
# ("name1","name2"): a value the FlashBlade reads as a list of values
VALUE_LIST = re.compile(r'^\(\s*"[^"]*"(\s*,\s*"[^"]*")*\s*\)$')
NOT_ONE_NAME = (
    "{0} {1!r} is not the name of one object: the array reads a comma as a "
    "separator of names and * as a pattern. Nothing was removed."
)
EMPTY_NAME = (
    "{0} {1!r} is not the name of one object: it is empty. Nothing was removed."
)
CONTROL_NAME = (
    "{0} {1!r} is not the name of one object: it holds a control character. "
    "Nothing was removed."
)
# A value that cannot be the name of one realm, each with its warning
NO_REALM_NAMES = [
    ("finance,sales", NOT_ONE_NAME),
    ("finance,", NOT_ONE_NAME),
    (",finance", NOT_ONE_NAME),
    ("finance*", NOT_ONE_NAME),
    ("fin*", NOT_ONE_NAME),
    ("*", NOT_ONE_NAME),
    ("", EMPTY_NAME),
    ("  ", EMPTY_NAME),
    ("finance\nsales", CONTROL_NAME),
]


def _matches(held, value):
    """A name against a value the FlashBlade reads as a pattern, whatever
    the letter case"""
    return fnmatch.fnmatchcase(held.lower(), value.lower())


def _asked(names):
    """The entries of a names parameter: a comma separates names, an empty
    entry is dropped and the white space around a name is ignored"""
    return [part.strip() for name in names for part in name.split(",") if part.strip()]


class _Realms:
    """A stateful stand-in for a FlashBlade with realms, realm connections
    and connection keys.

    Reads answer as Purity//FB 4.8 does: a name is found whatever its
    letter case, a comma separates names and * is a pattern; the filter of
    the realm connections compares a quoted value whatever its case, reads
    * as a pattern, has no escape for a quote, reads a value in parentheses
    as a list of double-quoted values and refuses any other value in
    parentheses. A connection that is created is recorded in created and
    held from then on. How a removing request reads a pattern or a list was not
    seen on an array, so the stand-in removes everything they match: the
    widest removal a request could cause. removed and invalidated record
    what the removing requests took away.
    """

    def __init__(self, realms=("finance",), destroyed=(), pairs=(), keys=None):
        self.realms = {name.lower(): name for name in realms}
        self.destroyed = {name.lower(): name for name in destroyed}
        self.pairs = [tuple(pair) for pair in pairs]
        self.keys = dict(keys or {})
        self.removed = []
        self.invalidated = []
        self.created = []
        self.refuse = {}

    def post_realm_connections(
        self, local_realm_names=None, remote_realm_names=None, **kwargs
    ):
        if "post_realm_connections" in self.refuse:
            return _response(400, error=self.refuse["post_realm_connections"])
        pair = (local_realm_names[0], remote_realm_names[0])
        self.created.append(pair)
        self.pairs.append(pair)
        connection = _connection()
        connection.local_realm.name, connection.remote_realm.name = pair
        return _response(items=[connection])

    def blade(self):
        blade = Mock()
        blade.get_remote_realms.return_value = _response(items=[Mock()])
        for method in (
            "get_realms",
            "get_realm_connections",
            "post_realm_connections",
            "delete_realm_connections",
            "get_realm_connections_connection_key",
            "delete_realm_connections_connection_key",
        ):
            setattr(blade, method, Mock(side_effect=getattr(self, method)))
        return blade

    def _found(self, names):
        """The live realms a names parameter selects, or an error response"""
        found = []
        if not _asked(names):
            return _response(400, error=BAD_PARAMETER)
        for name in _asked(names):
            if "*" in name:
                matched = [
                    held for key, held in self.realms.items() if _matches(key, name)
                ]
                if not matched:
                    return _response(400, error=REALM_NO_MATCH)
                found.extend(matched)
            elif name.lower() in self.destroyed:
                return _response(400, error=REALM_DESTROYED)
            elif name.lower() not in self.realms:
                return _response(400, error=REALM_MISSING)
            else:
                found.append(self.realms[name.lower()])
        return found

    def get_realms(self, destroyed=None, names=None, **kwargs):
        if "get_realms" in self.refuse:
            return _response(400, error=self.refuse["get_realms"])
        found = self._found(names)
        if not isinstance(found, list):
            return found
        items = []
        for name in found:
            realm = Mock()
            realm.name = name
            items.append(realm)
        return _response(items=items)

    def get_realm_connections(self, **kwargs):
        if "get_realm_connections" in self.refuse:
            return _response(400, error=self.refuse["get_realm_connections"])
        pairs = list(self.pairs)
        if "filter" in kwargs:
            if not PAIR_FILTER.match(kwargs["filter"]):
                return _response(400, error=ERR_SYNTAX)
            for side, value in re.findall(PAIR_TERM, kwargs["filter"]):
                index = 0 if side == "local_realm" else 1
                if VALUE_LIST.match(value):
                    listed = [entry.lower() for entry in re.findall('"([^"]*)"', value)]
                    pairs = [pair for pair in pairs if pair[index].lower() in listed]
                    continue
                if re.match(r"^\(.*\)$", value):
                    return _response(400, error=ERR_INVALID_VALUE.format(value))
                pairs = [pair for pair in pairs if _matches(pair[index], value)]
        items = []
        for local, remote in pairs:
            connection = _connection()
            connection.local_realm.name = local
            connection.remote_realm.name = remote
            items.append(connection)
        return _response(items=items)

    def delete_realm_connections(
        self, local_realm_names=None, remote_realm_names=None, **kwargs
    ):
        gone = [
            pair
            for pair in self.pairs
            if any(_matches(pair[0], name) for name in _asked(local_realm_names))
            and any(_matches(pair[1], name) for name in _asked(remote_realm_names))
        ]
        if not gone:
            return _response(400, error="Realm connection does not exist.")
        self.removed.extend(gone)
        self.pairs = [pair for pair in self.pairs if pair not in gone]
        return _response()

    def get_realm_connections_connection_key(self, realm_names=None, **kwargs):
        if "get_keys" in self.refuse:
            return _response(400, error=self.refuse["get_keys"])
        found = self._found(realm_names)
        if not isinstance(found, list):
            return found
        return _response(
            items=[_key() for name in found for index in range(self.keys.get(name, 0))]
        )

    def delete_realm_connections_connection_key(self, realm_names=None, **kwargs):
        found = self._found(realm_names)
        if not isinstance(found, list):
            return found
        for name in found:
            if self.keys.pop(name, 0):
                self.invalidated.append(name)
        return _response()


PAIRS = (
    ("finance", "finance-dr"),
    ("finance", "sales-dr"),
    ("sales", "finance-dr"),
    ("sales", "sales-dr"),
)


def _removal(array, check_mode=False, rest_version="2.30", **overrides):
    """Run a task against the stand-in and return (module, blade, get_system)"""
    module = _module(check_mode=check_mode, **overrides)
    blade = array.blade()
    with _patched_main(module, blade, rest_version=rest_version) as stack:
        get_system = stack.enter_context(
            patch(MODULE + ".get_system", return_value=blade)
        )
        _run()
    return module, blade, get_system


def _remove(array, **kwargs):
    """Run a task against the stand-in and return (module, blade)"""
    return _removal(array, **kwargs)[:2]


def _settled_by_the_task(array, module, blade, get_system, warning):
    """The task ended unchanged, with one warning, before the FlashBlade
    was contacted"""
    module.fail_json.assert_not_called()
    module.exit_json.assert_called_once_with(changed=False)
    module.warn.assert_called_once_with(warning)
    get_system.assert_not_called()
    assert blade.mock_calls == []
    assert array.removed == [] and array.invalidated == []


class TestRealmConnectionRemovalsAreIdempotent:
    """A removing task reports no change for what is not there or cannot be
    there, and removes only what it names"""

    def test_module_runs_with_the_name_helpers_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        for helper in (
            "absent_unless_one_object_name",
            "one_object_name",
            "same_object_name",
        ):
            assert getattr(sys.modules[MODULE], helper) is getattr(real_common, helper)

    def test_what_the_stand_in_does_with_a_pattern_and_a_list(self):
        array = _Realms(realms=("finance", "sales"), pairs=PAIRS)
        blade = array.blade()

        def pairs(text):
            answer = blade.get_realm_connections(filter=text)
            return [
                (item.local_realm.name, item.remote_realm.name) for item in answer.items
            ]

        assert pairs("local_realm.name='FINANCE' and remote_realm.name='*'") == [
            ("finance", "finance-dr"),
            ("finance", "sales-dr"),
        ]
        assert pairs("local_realm.name='finance,sales'") == []
        quoted = blade.get_realm_connections(filter="remote_realm.name='it's'")
        assert quoted.errors[0].message == ERR_SYNTAX
        listed = blade.get_realm_connections(filter="remote_realm.name='(a)'")
        assert listed.errors[0].message == ERR_INVALID_VALUE.format("(a)")
        assert len(blade.get_realms(destroyed=False, names=["*"]).items) == 2
        assert len(blade.get_realms(destroyed=False, names=["finance,"]).items) == 1
        missing = blade.get_realms(destroyed=False, names=["zz*"])
        assert missing.errors[0].message == REALM_NO_MATCH

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("option", ["realm", "remote_realm"])
    @pytest.mark.parametrize("name, warning", NO_REALM_NAMES)
    def test_name_of_no_realm_ends_the_disconnect_unchanged(
        self, name, warning, option, check_mode
    ):
        array = _Realms(realms=("finance", "sales"), pairs=PAIRS)
        module, blade, get_system = _removal(
            array, check_mode=check_mode, state="absent", **{option: name}
        )
        _settled_by_the_task(
            array, module, blade, get_system, warning.format(option, name)
        )
        assert array.pairs == list(PAIRS)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name, warning", NO_REALM_NAMES)
    def test_name_of_no_realm_ends_invalidate_keys_unchanged(
        self, name, warning, check_mode
    ):
        array = _Realms(realms=("finance", "sales"), keys={"finance": 2, "sales": 1})
        module, blade, get_system = _removal(
            array,
            check_mode=check_mode,
            realm=name,
            remote_realm=None,
            invalidate_keys=True,
        )
        _settled_by_the_task(
            array, module, blade, get_system, warning.format("realm", name)
        )
        assert array.keys == {"finance": 2, "sales": 1}

    @pytest.mark.parametrize(
        "overrides",
        [
            {"realm": "fin*", "connection_key": "key"},
            {"remote_realm": "finance-dr,sales-dr", "connection_key": "key"},
            {"realm": "*", "remote_realm": None, "generate_key": True},
            {"realm": "", "remote_realm": None, "generate_key": True},
            {
                "realm": "*",
                "remote_realm": None,
                "generate_key": True,
                "state": "absent",
            },
        ],
    )
    def test_only_a_removing_task_is_settled_by_its_names(self, overrides):
        array = _Realms(realms=("finance", "sales"), pairs=PAIRS)
        module, blade, get_system = _removal(array, check_mode=True, **overrides)

        for warning in module.warn.call_args_list:
            assert "is not the name of one object" not in warning[0][0]
        get_system.assert_called_once()
        blade.get_realms.assert_called_once_with(
            destroyed=False, names=[overrides.get("realm", "finance")]
        )
        assert array.pairs == list(PAIRS)

    def test_disconnect_without_remote_realm_still_fails(self):
        array = _Realms(pairs=PAIRS)
        module, blade, get_system = _removal(array, state="absent", remote_realm=None)

        module.fail_json.assert_called_once_with(
            msg="remote_realm is required to manage a realm connection"
        )
        get_system.assert_not_called()
        assert array.removed == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_only_the_pair_of_the_task_is_disconnected(self, check_mode):
        array = _Realms(realms=("finance", "sales"), pairs=PAIRS)
        module, blade = _remove(array, check_mode=check_mode, state="absent")

        blade.get_realm_connections.assert_called_once_with(
            filter="local_realm.name='finance' and remote_realm.name='finance-dr'"
        )
        module.exit_json.assert_called_once_with(changed=True, connection=None)
        if check_mode:
            blade.delete_realm_connections.assert_not_called()
            assert array.removed == []
        else:
            blade.delete_realm_connections.assert_called_once_with(
                local_realm_names=["finance"], remote_realm_names=["finance-dr"]
            )
            assert array.removed == [("finance", "finance-dr")]

    @pytest.mark.parametrize(
        "realm, remote_realm",
        [
            ("FINANCE", "Finance-DR"),
            (" finance ", "finance-dr  "),
            ("Finance", "\tFINANCE-DR"),
        ],
    )
    def test_pair_is_disconnected_under_the_names_the_array_keeps(
        self, realm, remote_realm
    ):
        array = _Realms(realms=("finance", "sales"), pairs=PAIRS)
        module, blade = _remove(
            array, state="absent", realm=realm, remote_realm=remote_realm
        )

        blade.delete_realm_connections.assert_called_once_with(
            local_realm_names=["finance"], remote_realm_names=["finance-dr"]
        )
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True, connection=None)
        assert array.removed == [("finance", "finance-dr")]

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "remote_realm, sent",
        [
            ("it's", "local_realm.name='finance'"),
            ("x' or remote_realm.name='finance-dr", "local_realm.name='finance'"),
            ("(finance-dr)", "local_realm.name='finance'"),
            ('("finance-dr")', "local_realm.name='finance'"),
            (
                "finance-dr?",
                "local_realm.name='finance' and remote_realm.name='finance-dr?'",
            ),
        ],
    )
    def test_value_the_filter_cannot_hold_disconnects_nothing(
        self, remote_realm, sent, check_mode
    ):
        array = _Realms(realms=("finance", "sales"), pairs=PAIRS)
        module, blade = _remove(
            array, check_mode=check_mode, state="absent", remote_realm=remote_realm
        )

        blade.get_realm_connections.assert_called_once_with(filter=sent)
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False, connection=None)
        assert array.removed == []

    def test_both_names_out_of_the_filter_reads_every_connection(self):
        array = _Realms(realms=("fin(1)",), pairs=PAIRS + (("fin(1)", "dr(1)"),))
        module, blade = _remove(
            array, state="absent", realm="FIN(1)", remote_realm="DR(1)"
        )

        blade.get_realm_connections.assert_called_once_with()
        blade.delete_realm_connections.assert_called_once_with(
            local_realm_names=["fin(1)"], remote_realm_names=["dr(1)"]
        )
        assert array.removed == [("fin(1)", "dr(1)")]

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_answer_with_other_connections_disconnects_none_of_them(self, check_mode):
        # a FlashBlade that answers the read with every connection it holds
        array = _Realms(pairs=PAIRS)
        blade_answer = array.get_realm_connections()
        with patch.object(array, "get_realm_connections", return_value=blade_answer):
            module, blade = _remove(
                array, check_mode=check_mode, state="absent", remote_realm="other-dr"
            )

        module.exit_json.assert_called_once_with(changed=False, connection=None)
        blade.delete_realm_connections.assert_not_called()

    def test_missing_pair_is_unchanged_without_a_warning(self):
        array = _Realms(pairs=PAIRS[1:])
        for check_mode in (True, False):
            module, blade = _remove(array, check_mode=check_mode, state="absent")
            module.exit_json.assert_called_once_with(changed=False, connection=None)
            module.warn.assert_not_called()
        assert array.removed == []

    def test_refused_read_of_the_connections_still_fails(self):
        array = _Realms(pairs=PAIRS)
        array.refuse["get_realm_connections"] = REALM_READ_REFUSED
        module, blade = _remove(array, state="absent")

        module.fail_json.assert_called_once_with(
            msg="Failed to read realm connections. Error: " + REALM_READ_REFUSED
        )
        assert array.removed == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_state_present_reads_the_pair_as_before(self, check_mode):
        array = _Realms(pairs=PAIRS)
        module, blade = _remove(
            array,
            check_mode=check_mode,
            realm="FINANCE",
            remote_realm="Finance-DR",
            connection_key="key",
        )

        blade.get_realm_connections.assert_called_once_with(
            filter="local_realm.name='FINANCE' and remote_realm.name='Finance-DR'"
        )
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(
            changed=False,
            connection={
                "local_realm": "finance",
                "remote_realm": "finance-dr",
                "status": "CONNECTED",
            },
        )
        assert array.created == [] and array.removed == []

    # ---------------- connection keys ----------------

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("realm", ["sales", "tenant::finance"])
    def test_invalidate_keys_of_a_missing_realm_is_unchanged(self, realm, check_mode):
        array = _Realms(keys={"finance": 2})
        module, blade = _remove(
            array,
            check_mode=check_mode,
            realm=realm,
            remote_realm=None,
            invalidate_keys=True,
        )

        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False, keys_invalidated=0)
        blade.get_realm_connections_connection_key.assert_not_called()
        assert array.keys == {"finance": 2}

    def test_invalidate_keys_of_a_realm_that_went_away_is_unchanged(self):
        array = _Realms(keys={"finance": 2})
        array.refuse["get_keys"] = REALM_MISSING
        module, blade = _remove(array, remote_realm=None, invalidate_keys=True)

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False, keys_invalidated=0)
        blade.delete_realm_connections_connection_key.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_invalidate_keys_of_a_destroyed_realm_still_fails(self, check_mode):
        array = _Realms(realms=(), destroyed=("finance",), keys={"finance": 2})
        module, blade = _remove(
            array, check_mode=check_mode, remote_realm=None, invalidate_keys=True
        )

        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg="Realm finance is not available. Error: Realm has been destroyed. "
            "Recover it with purefb_realm before managing its realm connections "
            "or connection keys."
        )
        assert array.keys == {"finance": 2}

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_invalidate_keys_fails_on_a_refused_realm_lookup(self, check_mode):
        array = _Realms(keys={"finance": 2})
        array.refuse["get_realms"] = REALM_READ_REFUSED
        module, blade = _remove(
            array, check_mode=check_mode, remote_realm=None, invalidate_keys=True
        )

        module.exit_json.assert_not_called()
        assert REALM_READ_REFUSED in module.fail_json.call_args[1]["msg"]

    @pytest.mark.parametrize("realm", ["FINANCE", " finance "])
    def test_keys_are_invalidated_under_the_name_the_array_keeps(self, realm):
        array = _Realms(realms=("finance", "sales"), keys={"finance": 2, "sales": 1})
        module, blade = _remove(
            array, realm=realm, remote_realm=None, invalidate_keys=True
        )

        blade.delete_realm_connections_connection_key.assert_called_once_with(
            realm_names=["finance"]
        )
        module.exit_json.assert_called_once_with(changed=True, keys_invalidated=2)
        assert array.keys == {"sales": 1}

    # ---------------- a FlashBlade without realm connections ----------------

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_disconnect_below_rest_2_25_is_unchanged(self, check_mode):
        array = _Realms(pairs=PAIRS)
        module, blade = _remove(
            array, check_mode=check_mode, rest_version="2.24", state="absent"
        )

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False, connection=None)
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_invalidate_keys_below_rest_2_25_is_unchanged(self, check_mode):
        array = _Realms(keys={"finance": 2})
        module, blade = _remove(
            array,
            check_mode=check_mode,
            rest_version="2.24",
            remote_realm=None,
            invalidate_keys=True,
        )

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False, keys_invalidated=0)
        assert blade.mock_calls == []

    @pytest.mark.parametrize(
        "overrides",
        [
            {"connection_key": "key"},
            {"remote_realm": None, "generate_key": True},
            {"remote_realm": None, "generate_key": True, "state": "absent"},
        ],
    )
    def test_creating_task_below_rest_2_25_still_fails(self, overrides):
        array = _Realms()
        module, blade = _remove(array, rest_version="2.24", **overrides)

        module.exit_json.assert_not_called()
        assert "Purity//FB 4.8.0" in module.fail_json.call_args[1]["msg"]
        assert blade.mock_calls == []


class TestRealmConnectionOfTheTaskOnly:
    """state=present takes only the connection of the two realms it names

    The filter of the look-up reads a * in a name as a pattern, a name in
    parentheses as a list of names and the text after a quote as more of
    the filter, so its answer can hold the connection of another pair.
    """

    # remote realm names under which the filter answers with the connection
    # of finance to finance-dr or to sales-dr
    OTHER_PAIRS = ["finance-*", "*", "*-dr", '("finance-dr")', '("x","sales-dr")']
    # remote realm names the filter cannot hold
    NOT_READ = ["it's", "finance-dr'", "(finance-dr)", "x' or remote_realm.name='*"]

    def test_what_the_stand_in_does_with_a_list_of_values(self):
        array = _Realms(realms=("finance", "sales"), pairs=PAIRS)
        blade = array.blade()
        answer = blade.get_realm_connections(
            filter="local_realm.name='finance' and "
            'remote_realm.name=\'("x","SALES-DR")\''
        )

        assert [
            (item.local_realm.name, item.remote_realm.name) for item in answer.items
        ] == [("finance", "sales-dr")]

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("remote_realm", OTHER_PAIRS)
    def test_connection_of_another_pair_is_not_reported_as_the_one_asked_for(
        self, remote_realm, check_mode
    ):
        array = _Realms(realms=("finance", "sales"), pairs=PAIRS)
        module, blade = _remove(
            array,
            check_mode=check_mode,
            remote_realm=remote_realm,
            connection_key="key",
        )

        module.fail_json.assert_not_called()
        result = module.exit_json.call_args[1]
        assert result["changed"] is True
        assert array.removed == []
        if check_mode:
            assert result["connection"] is None
            assert array.created == []
        else:
            # the create is sent under the names of the task: the array decides
            assert array.created == [("finance", remote_realm)]

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("remote_realm", NOT_READ)
    def test_name_the_filter_cannot_hold_is_left_out_of_it(
        self, remote_realm, check_mode
    ):
        array = _Realms(realms=("finance", "sales"), pairs=PAIRS)
        array.refuse["post_realm_connections"] = REMOTE_REALM_MISSING
        module, blade = _remove(
            array,
            check_mode=check_mode,
            remote_realm=remote_realm,
            connection_key="key",
        )

        blade.get_realm_connections.assert_called_once_with(
            filter="local_realm.name='finance'"
        )
        assert array.created == [] and array.removed == []
        if check_mode:
            module.fail_json.assert_not_called()
            assert module.exit_json.call_args[1]["changed"] is True
        else:
            msg = module.fail_json.call_args[1]["msg"]
            assert msg.startswith(
                "Failed to connect realm finance to remote realm {0}. Error: "
                "{1}".format(remote_realm, REMOTE_REALM_MISSING)
            )

    def test_no_filter_when_neither_name_can_stand_in_one(self):
        blade = Mock()
        blade.get_realm_connections.return_value = _response(items=[_connection()])
        module = _module(realm="fin'ance", remote_realm="(finance-dr)")

        assert get_connection(module, blade) is None
        blade.get_realm_connections.assert_called_once_with()

    @pytest.mark.parametrize(
        "realm, remote_realm",
        [
            ("finance", "finance-dr"),
            ("FINANCE", "Finance-DR"),
            ("Finance", "FINANCE-dr"),
        ],
    )
    def test_pair_is_found_in_any_letter_case_with_the_same_filter(
        self, realm, remote_realm
    ):
        array = _Realms(realms=("finance", "sales"), pairs=PAIRS)
        blade = array.blade()
        module = _module(realm=realm, remote_realm=remote_realm)

        found = get_connection(module, blade)

        assert (found.local_realm.name, found.remote_realm.name) == (
            "finance",
            "finance-dr",
        )
        blade.get_realm_connections.assert_called_once_with(
            filter="local_realm.name='{0}' and remote_realm.name='{1}'".format(
                realm, remote_realm
            )
        )

    def test_names_with_blanks_around_them_go_into_the_filter_as_given(self):
        """state=present sends the names as the task gives them."""
        array = _Realms(realms=("finance", "sales"), pairs=PAIRS)
        blade = array.blade()
        module = _module(realm=" finance ", remote_realm="finance-dr ")

        assert get_connection(module, blade) is None
        blade.get_realm_connections.assert_called_once_with(
            filter="local_realm.name=' finance ' and remote_realm.name='finance-dr '"
        )

    def test_connection_of_another_pair_in_the_answer_is_not_taken(self):
        """An array that answers with every connection, whatever the filter"""
        blade = Mock()
        other = _connection()
        other.remote_realm.name = "sales-dr"
        mine = _connection()
        blade.get_realm_connections.return_value = _response(items=[other, mine])

        assert get_connection(_module(), blade) is mine

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_wait_looks_for_the_pair_of_the_task_only(self, check_mode):
        """A connection of another pair that is connected does not end the wait
        of a connection that is still connecting."""
        blade = Mock()
        other = _connection("CONNECTED")
        other.remote_realm.name = "sales-dr"
        blade.get_realms.return_value = _response(items=[Mock()])
        blade.get_realm_connections.return_value = _response(
            items=[other, _connection("CONNECTING")]
        )
        module = _module(check_mode=check_mode, wait=True, wait_timeout=0)
        with _patched_main(module, blade):
            _run()

        msg = module.fail_json.call_args[1]["msg"]
        assert "did not reach CONNECTED within 0 seconds" in msg
        assert "Last status: CONNECTING" in msg


# The status of a working realm connection: the FlashBlade reports it in lower
# case (Purity//FB 4.8.8 and 4.8.9), the REST API reference names it in upper
# case.
CONNECTED_AS_REPORTED = ["connected", "CONNECTED", "Connected"]
# A status that is not the one of a working connection, in both spellings.
# disconnected ends in the word connected and must not be taken for it.
NOT_CONNECTED = [
    "connecting",
    "CONNECTING",
    "disconnected",
    "DISCONNECTED",
    "unreachable",
    "UNREACHABLE",
    None,
]


def _pair(status):
    return {"local_realm": "finance", "remote_realm": "finance-dr", "status": status}


class TestWaitReadsTheStatusInAnyLetterCase:
    """wait ends on a connection that is reported as connected, whatever the
    letter case of the status, and the status is returned as it is reported"""

    @pytest.mark.parametrize("status", CONNECTED_AS_REPORTED)
    def test_new_connection_that_is_connected_ends_the_wait(self, status):
        module = _module(connection_key="oob-key", wait=True, wait_timeout=60)
        blade = _blade()
        blade.get_realm_connections.side_effect = [
            _response(items=[]),
            _response(items=[_connection(status)]),
        ]
        blade.post_realm_connections.return_value = _response(
            items=[_connection(status)]
        )
        with _patched_main(module, blade) as stack:
            stack.enter_context(patch(MODULE + ".RealmConnectionPost"))
            mock_time = stack.enter_context(patch(MODULE + ".time"))
            # the clock is past the timeout at the first look after the read
            mock_time.time.side_effect = [0, 1000]
            _run()

        module.fail_json.assert_not_called()
        mock_time.sleep.assert_not_called()
        assert blade.get_realm_connections.call_count == 2
        blade.post_realm_connections.assert_called_once()
        module.exit_json.assert_called_once_with(changed=True, connection=_pair(status))

    @pytest.mark.parametrize("status", CONNECTED_AS_REPORTED)
    @pytest.mark.parametrize("first", ["connecting", "CONNECTING"])
    def test_new_connection_is_polled_until_it_is_connected(self, first, status):
        module = _module(connection_key="oob-key", wait=True, wait_timeout=60)
        blade = _blade()
        blade.get_realm_connections.side_effect = [
            _response(items=[]),
            _response(items=[_connection(first)]),
            _response(items=[_connection(status)]),
        ]
        blade.post_realm_connections.return_value = _response(
            items=[_connection(first)]
        )
        with _patched_main(module, blade) as stack:
            stack.enter_context(patch(MODULE + ".RealmConnectionPost"))
            mock_time = stack.enter_context(patch(MODULE + ".time"))
            mock_time.time.side_effect = [0, 1, 1000]
            _run()

        module.fail_json.assert_not_called()
        mock_time.sleep.assert_called_once_with(5)
        assert blade.get_realm_connections.call_count == 3
        module.exit_json.assert_called_once_with(changed=True, connection=_pair(status))

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("status", CONNECTED_AS_REPORTED)
    def test_existing_connection_that_is_connected_is_not_waited_for(
        self, status, check_mode
    ):
        module = _module(check_mode=check_mode, wait=True, wait_timeout=60)
        blade = _blade(connections=[_connection(status)])
        with _patched_main(module, blade) as stack:
            mock_time = stack.enter_context(patch(MODULE + ".time"))
            mock_time.time.side_effect = [0, 1000]
            _run()

        module.fail_json.assert_not_called()
        blade.get_realm_connections.assert_called_once()
        mock_time.time.assert_not_called()
        mock_time.sleep.assert_not_called()
        blade.post_realm_connections.assert_not_called()
        module.exit_json.assert_called_once_with(
            changed=False, connection=_pair(status)
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("status", CONNECTED_AS_REPORTED)
    @pytest.mark.parametrize("first", ["connecting", "CONNECTING"])
    def test_existing_connection_is_polled_until_it_is_connected(
        self, first, status, check_mode
    ):
        module = _module(check_mode=check_mode, wait=True, wait_timeout=60)
        blade = _blade()
        blade.get_realm_connections.side_effect = [
            _response(items=[_connection(first)]),
            _response(items=[_connection(first)]),
            _response(items=[_connection(status)]),
        ]
        with _patched_main(module, blade) as stack:
            mock_time = stack.enter_context(patch(MODULE + ".time"))
            mock_time.time.side_effect = [0, 1, 1000]
            _run()

        module.fail_json.assert_not_called()
        mock_time.sleep.assert_called_once_with(5)
        blade.post_realm_connections.assert_not_called()
        module.exit_json.assert_called_once_with(
            changed=False, connection=_pair(status)
        )

    def test_check_mode_create_with_wait_sends_nothing_and_does_not_wait(self):
        module = _module(check_mode=True, connection_key="oob-key", wait=True)
        blade = _blade()
        with _patched_main(module, blade) as stack:
            mock_time = stack.enter_context(patch(MODULE + ".time"))
            _run()

        module.fail_json.assert_not_called()
        blade.get_realm_connections.assert_called_once()
        blade.post_realm_connections.assert_not_called()
        mock_time.time.assert_not_called()
        mock_time.sleep.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True, connection=None)

    @pytest.mark.parametrize("status", NOT_CONNECTED)
    def test_new_connection_in_another_status_times_out(self, status):
        module = _module(connection_key="oob-key", wait=True, wait_timeout=30)
        blade = _blade()
        blade.get_realm_connections.side_effect = [
            _response(items=[]),
            _response(items=[_connection(status)]),
            _response(items=[_connection(status)]),
        ]
        blade.post_realm_connections.return_value = _response(
            items=[_connection(status)]
        )
        with _patched_main(module, blade) as stack:
            stack.enter_context(patch(MODULE + ".RealmConnectionPost"))
            mock_time = stack.enter_context(patch(MODULE + ".time"))
            mock_time.time.side_effect = [0, 29, 30]
            _run()

        module.exit_json.assert_not_called()
        mock_time.sleep.assert_called_once_with(5)
        assert blade.get_realm_connections.call_count == 3
        module.fail_json.assert_called_once_with(
            msg="Realm connection finance to finance-dr did not reach CONNECTED "
            "within 30 seconds. Last status: {0}".format(status),
            changed=True,
            connection=_pair(status),
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("status", NOT_CONNECTED)
    def test_existing_connection_in_another_status_times_out(self, status, check_mode):
        module = _module(check_mode=check_mode, wait=True, wait_timeout=30)
        blade = _blade(connections=[_connection(status)])
        with _patched_main(module, blade) as stack:
            mock_time = stack.enter_context(patch(MODULE + ".time"))
            mock_time.time.side_effect = [0, 30]
            _run()

        module.exit_json.assert_not_called()
        mock_time.sleep.assert_not_called()
        blade.post_realm_connections.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg="Realm connection finance to finance-dr did not reach CONNECTED "
            "within 30 seconds. Last status: {0}".format(status),
            changed=False,
            connection=_pair(status),
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("status", CONNECTED_AS_REPORTED + NOT_CONNECTED)
    def test_without_wait_the_status_is_returned_as_reported(self, status, check_mode):
        """Regression: the status decides nothing without wait."""
        module = _module(check_mode=check_mode, connection_key="oob-key")
        blade = _blade(connections=[_connection(status)])
        with _patched_main(module, blade) as stack:
            mock_time = stack.enter_context(patch(MODULE + ".time"))
            _run()

        mock_time.time.assert_not_called()
        blade.post_realm_connections.assert_not_called()
        module.exit_json.assert_called_once_with(
            changed=False, connection=_pair(status)
        )

    def test_documentation_names_the_status_as_it_is_reported(self):
        text = " ".join(sys.modules[MODULE].DOCUMENTATION.split())
        assert "to report the status C(connected) before returning" in text
        assert "compared without regard to letter case" in text
        assert "Seconds to wait for the status C(connected)" in text
        assert "report C(CONNECTED)" not in text
        returned = " ".join(sys.modules[MODULE].RETURN.split())
        assert "sample: connected" in returned
        assert "sample: CONNECTED" not in returned
        assert "A working connection is reported as C(connected)" in returned
        for value in ("CONNECTING", "CONNECTED", "DISCONNECTED", "UNREACHABLE"):
            assert "C({0})".format(value) in returned
        # the first example waits for the connection
        assert "wait: true" in sys.modules[MODULE].EXAMPLES
