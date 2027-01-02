# Copyright: (c) 2026, Everpure Ansible Team <pure-ansible-team@everpuredata.com>
# GNU General Public License v3.0+ (see COPYING.GPLv3 or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Unit tests for purefb_remote_cred module."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import sys
import multiprocessing
import ctypes
import fnmatch
from unittest.mock import Mock, call, patch, MagicMock

import pytest
import yaml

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

from plugins.module_utils.version import LooseVersion as RealLooseVersion

# What the module says about a fleet context is the collection's own text.
from plugins.module_utils.common import (
    context_not_in_fleet as real_context_not_in_fleet,
)
from plugins.modules import purefb_remote_cred
from plugins.modules.purefb_remote_cred import main

MOD = "plugins.modules.purefb_remote_cred"
ABSENT = "Remote credentials does not exist."
NO_MATCH = "Remote credentials was not found."
ONE_NAME = "Cannot process more than one name at a time."
NOT_PERMITTED = "Operation not permitted."
NO_TARGET = "Target does not exist."
NO_CONNECTION = "Array connection does not exist."
NO_REALM = "Realm does not exist."
# What the array answers to a credential in a realm for an array connection
REALM_ON_ARRAY_CONNECTION = (
    "Remote credentials using an array connection cannot be created in a "
    "realm scope."
)
# Stands for the answer of an array without realms (REST below 2.19) to a
# name with ::, which is not known: not an array text
OLDER_ARRAY_ANSWER = "refused by an array without realms"
LIST_OR_PATTERN = "the array reads a comma as a separator of names and * as a pattern"
KEY = "FAKEACCESSKEY0000001"
OTHER_KEY = "FAKEACCESSKEY0000002"
SECRET = "fakeRemoteSecretNotReal000000000000000000000"
BODY = {"access_key_id": KEY, "secret_access_key": SECRET}
# The name of the array that receives the requests
LOCAL = "fb-local"
# What an array administrator sees: one connected array, two S3 targets.
CONNECTIONS = (("arrayb", "10.10.10.30", "connected"),)
TARGETS = (("target1", "connecting"), ("target2", "connected"))
# The realms of the array and the targets that are shared with them.
REALMS = ("realm1", "realm2")
SHARED = {"target1": ("realm1", "realm2")}


def _module(check_mode=False, **overrides):
    module = Mock()
    module.params = {
        "name": "cred1",
        "target": "target1",
        "state": "present",
        "access_key": KEY,
        "secret": SECRET,
        "force": False,
        "context": "",
    }
    module.params.update(overrides)
    module.check_mode = check_mode
    module.exit_json = Mock(side_effect=SystemExit)
    module.fail_json = Mock(side_effect=SystemExit)
    return module


def _valid(items=None):
    res = Mock()
    res.status_code = 200
    res.items = iter(items or [])
    return res


def _error(message, status_code=400):
    """An error answer of the SDK: it has errors and no items."""
    error = Mock()
    error.message = message
    res = Mock(spec=["status_code", "errors"])
    res.status_code = status_code
    res.errors = [error]
    return res


def _connection(name, address, status):
    """An array connection as GET /array-connections returns it."""
    connection = Mock()
    connection.remote = Mock()
    connection.remote.name = name
    connection.management_address = address
    connection.status = status
    return connection


def _target(name, status):
    """An S3 target as GET /targets returns it."""
    target = Mock()
    target.name = name
    target.status = status
    return target


def _cred(name, access_key):
    """A remote credential as GET /object-store-remote-credentials returns it."""
    cred = Mock()
    cred.name = name
    cred.access_key_id = access_key
    return cred


def _blade(
    creds=(),
    connections=CONNECTIONS,
    targets=TARGETS,
    realm_admin=None,
    realm_connected=False,
):
    """An array that answers the way Purity//FB does.

    creds are (full name, access key ID) pairs. The array keeps a remote
    credential under target/name and matches names without regard to case.
    A read takes a comma for the separator of a list of names and * for a
    pattern; a write takes one name. Asked for an array connection or a
    target by name, the array answers "does not exist" when it has none of
    that name. With realm_admin the array answers an administrator whose
    management access is limited to that realm: what lies outside of that
    realm is answered as if it did not exist, except that a realm outside of
    it is read as an empty list. A realm that does not exist is "does not
    exist" for every identity. With realm_connected the realm of that
    administrator has a realm connection: the array then shows it the array
    connections, without their addresses. A credential in a realm is refused
    for an array connection, whoever asks.
    """
    blade = Mock()
    blade.creds = dict((name.lower(), (name, key)) for name, key in creds)

    def visible(full_name):
        realm = full_name.split("/", 1)[1].rpartition("::")[0]
        return realm_admin is None or realm.lower() == realm_admin

    def get_creds(names=None, **kwargs):
        found = []
        for name in names[0].lower().split(","):
            matches = [
                stored
                for key, stored in sorted(blade.creds.items())
                if fnmatch.fnmatchcase(key, name) and visible(stored[0])
            ]
            if not matches:
                return _error(NO_MATCH if "*" in name else ABSENT)
            found.extend(matches)
        return _valid([_cred(*stored) for stored in found])

    def post_creds(names=None, remote_credentials=None, **kwargs):
        if "," in names[0]:
            return _error(ONE_NAME)
        remote, name = names[0].split("/", 1)
        realm = name.rpartition("::")[0]
        if not visible(names[0]):
            return _error(NOT_PERMITTED)
        if realm and realm not in REALMS:
            return _error("Realm does not exist.")
        if realm and remote.lower() in [held[0].lower() for held in blade.connections]:
            return _error(REALM_ON_ARRAY_CONNECTION)
        if realm and realm not in SHARED.get(remote.lower(), ()):
            return _error(
                "Target '{0}' is not shared into realm '{1}'.".format(remote, realm)
            )
        blade.creds[names[0].lower()] = (names[0], remote_credentials["access_key_id"])
        return _valid()

    def patch_creds(names=None, remote_credentials=None, **kwargs):
        if "," in names[0]:
            return _error(ONE_NAME)
        stored = blade.creds[names[0].lower()]
        blade.creds[names[0].lower()] = (
            stored[0],
            remote_credentials["access_key_id"],
        )
        return _valid()

    def delete_creds(names=None, **kwargs):
        if "," in names[0]:
            return _error(ONE_NAME)
        del blade.creds[names[0].lower()]
        return _valid()

    def get_connections(remote_names=None, **kwargs):
        found = [
            connection
            for connection in blade.connections
            if remote_names is None or connection[0].lower() == remote_names[0].lower()
        ]
        if remote_names and not found:
            return _error(NO_CONNECTION)
        if realm_admin and realm_connected:
            # the connections without their addresses
            return _valid(
                [_connection(held[0], None, held[2]) for held in found],
            )
        if realm_admin:
            # 200 and no item, also for a connection asked for by its name
            return _valid()
        return _valid([_connection(*connection) for connection in found])

    def get_targets(names=None, **kwargs):
        found = [
            target
            for target in blade.targets
            if (names is None or target[0].lower() == names[0].lower())
            and (realm_admin is None or realm_admin in SHARED.get(target[0], ()))
        ]
        if names and not found:
            # Also the answer for a target that is not shared with the realm
            return _error(NO_TARGET)
        return _valid([_target(*target) for target in found])

    def get_realms(names=None, **kwargs):
        realm = names[0].strip().lower()
        if realm not in REALMS:
            return _error(NO_REALM)
        if realm_admin and realm != realm_admin:
            # 200 and no item for a realm outside of the scope of the identity
            return _valid()
        stored = Mock()
        stored.name = realm
        return _valid([stored])

    local = Mock()
    local.name = LOCAL
    blade.connections = list(connections)
    blade.targets = list(targets)
    blade.get_realms.side_effect = get_realms
    blade.get_arrays.side_effect = lambda **kw: _valid([local])
    blade.get_array_connections.side_effect = get_connections
    blade.get_targets.side_effect = get_targets
    blade.get_fleets.side_effect = lambda **kw: _valid()
    blade.get_object_store_remote_credentials.side_effect = get_creds
    blade.post_object_store_remote_credentials.side_effect = post_creds
    blade.patch_object_store_remote_credentials.side_effect = patch_creds
    blade.delete_object_store_remote_credentials.side_effect = delete_creds
    if realm_admin:
        # It is refused the fleet, sees no array connection and only the
        # targets that are shared with its realm.
        blade.get_fleets.side_effect = lambda **kw: _error(NOT_PERMITTED)
    return blade


def _run(module, blade, api_version="2.30", has_sdk=True):
    """Run main() with the module and blade mocks; return the AnsibleModule mock.

    The stand-in for the login to the array is kept as module.login, the one
    for the read of the REST version as module.versions.
    """
    with patch(MOD + ".AnsibleModule", return_value=module) as ansible_module, patch(
        MOD + ".get_system", return_value=blade
    ) as module.login, patch(MOD + ".purefb_argument_spec", return_value={}), patch(
        MOD + ".HAS_PYPURECLIENT", has_sdk
    ), patch(
        MOD + ".get_rest_api_version", return_value=api_version
    ) as module.versions, patch(
        MOD + ".LooseVersion", RealLooseVersion
    ), patch(
        MOD + ".context_not_in_fleet", real_context_not_in_fleet, create=True
    ), patch(
        MOD + ".ObjectStoreRemoteCredentialsPost", side_effect=lambda **kw: kw
    ), patch(
        MOD + ".ObjectStoreRemoteCredentials", side_effect=lambda **kw: kw
    ), patch(
        MOD + ".get_error_message", side_effect=lambda res: res.errors[0].message
    ):
        try:
            main()
        except SystemExit:
            pass
    return ansible_module


def _apply(blade, check_mode=False, api_version="2.30", **params):
    """Run one task against the array; return its module mock."""
    module = _module(check_mode=check_mode, **params)
    _run(module, blade, api_version=api_version)
    return module


def _changed(module):
    module.fail_json.assert_not_called()
    module.exit_json.assert_called_once()
    return module.exit_json.call_args[1]["changed"]


def _failure(module):
    """The message of the one and only fail_json; nothing may exit after it."""
    module.fail_json.assert_called_once()
    module.exit_json.assert_not_called()
    return module.fail_json.call_args[1]["msg"]


def _unchanged_message(module):
    """The message of a task that ended unchanged."""
    assert _changed(module) is False
    return module.exit_json.call_args[1].get("msg")


def _no_target(target, name="cred1"):
    return "Target {0} does not exist, so it has no remote credential {1}.".format(
        target, name
    )


def _no_writes(blade):
    blade.post_object_store_remote_credentials.assert_not_called()
    blade.patch_object_store_remote_credentials.assert_not_called()
    blade.delete_object_store_remote_credentials.assert_not_called()


def _stored(blade):
    """The remote credentials of the array: full name -> access key ID."""
    return dict(blade.creds.values())


def _not_asked(blade):
    """The task was refused before the array was asked anything."""
    blade.get_fleets.assert_not_called()
    blade.get_array_connections.assert_not_called()
    blade.get_targets.assert_not_called()
    blade.get_realms.assert_not_called()
    blade.get_object_store_remote_credentials.assert_not_called()
    _no_writes(blade)


class TestCreate:
    """state=present for a credential that does not exist"""

    def test_create_then_unchanged(self):
        blade = _blade()
        assert _changed(_apply(blade)) is True
        assert _changed(_apply(blade)) is False
        blade.post_object_store_remote_credentials.assert_called_once_with(
            names=["target1/cred1"], remote_credentials=BODY
        )
        blade.patch_object_store_remote_credentials.assert_not_called()
        assert _stored(blade) == {"target1/cred1": KEY}

    def test_create_check_mode_sends_nothing(self):
        blade = _blade()
        assert _changed(_apply(blade, check_mode=True)) is True
        _no_writes(blade)

    def test_create_for_a_connected_array(self):
        blade = _blade()
        assert _changed(_apply(blade, target="arrayb")) is True
        assert _changed(_apply(blade, target="arrayb")) is False
        assert _stored(blade) == {"arrayb/cred1": KEY}

    def test_target_is_read_only_when_no_array_connection_matches(self):
        blade = _blade()
        _apply(blade, target="arrayb")
        blade.get_targets.assert_not_called()

    def test_create_refused_by_the_array(self):
        blade = _blade()
        blade.post_object_store_remote_credentials.side_effect = lambda **kw: _error(
            NOT_PERMITTED
        )
        assert _failure(_apply(blade)) == (
            "Failed to create remote credential target1/cred1. "
            "Error: Operation not permitted."
        )

    def test_other_credentials_of_the_target_are_untouched(self):
        blade = _blade(creds=[("target1/cred2", OTHER_KEY)])
        assert _changed(_apply(blade)) is True
        assert _stored(blade) == {"target1/cred1": KEY, "target1/cred2": OTHER_KEY}

    def test_same_name_on_another_target_is_another_credential(self):
        blade = _blade(creds=[("target2/cred1", OTHER_KEY)])
        assert _changed(_apply(blade)) is True
        assert _stored(blade) == {"target1/cred1": KEY, "target2/cred1": OTHER_KEY}


class TestUpdate:
    """state=present for a credential that exists"""

    def test_new_access_key_then_unchanged(self):
        blade = _blade(creds=[("target1/cred1", OTHER_KEY)])
        assert _changed(_apply(blade)) is True
        assert _changed(_apply(blade)) is False
        blade.patch_object_store_remote_credentials.assert_called_once_with(
            names=["target1/cred1"], remote_credentials=BODY
        )
        blade.post_object_store_remote_credentials.assert_not_called()
        assert _stored(blade) == {"target1/cred1": KEY}

    def test_new_access_key_check_mode_sends_nothing(self):
        blade = _blade(creds=[("target1/cred1", OTHER_KEY)])
        assert _changed(_apply(blade, check_mode=True)) is True
        _no_writes(blade)
        assert _stored(blade) == {"target1/cred1": OTHER_KEY}

    def test_same_access_key_is_unchanged(self):
        """The secret cannot be read back, so it is not compared."""
        blade = _blade(creds=[("target1/cred1", KEY)])
        assert _changed(_apply(blade, secret="anotherSecretNotReal")) is False
        _no_writes(blade)

    def test_force_sends_the_keys_on_every_run(self):
        blade = _blade(creds=[("target1/cred1", KEY)])
        assert _changed(_apply(blade, force=True)) is True
        assert _changed(_apply(blade, force=True)) is True
        assert blade.patch_object_store_remote_credentials.call_count == 2

    def test_force_check_mode_sends_nothing(self):
        blade = _blade(creds=[("target1/cred1", KEY)])
        assert _changed(_apply(blade, force=True, check_mode=True)) is True
        _no_writes(blade)

    def test_update_refused_by_the_array(self):
        blade = _blade(creds=[("target1/cred1", OTHER_KEY)])
        blade.patch_object_store_remote_credentials.side_effect = lambda **kw: _error(
            NOT_PERMITTED
        )
        assert _failure(_apply(blade)) == (
            "Failed to update remote credential target1/cred1. "
            "Error: Operation not permitted."
        )


class TestDelete:
    """state=absent"""

    def test_delete_then_unchanged(self):
        blade = _blade(creds=[("target1/cred1", KEY)])
        assert _changed(_apply(blade, state="absent")) is True
        assert _changed(_apply(blade, state="absent")) is False
        blade.delete_object_store_remote_credentials.assert_called_once_with(
            names=["target1/cred1"]
        )
        assert not _stored(blade)

    def test_delete_check_mode_sends_nothing(self):
        blade = _blade(creds=[("target1/cred1", KEY)])
        assert _changed(_apply(blade, state="absent", check_mode=True)) is True
        _no_writes(blade)

    def test_delete_needs_no_keys(self):
        blade = _blade(creds=[("target1/cred1", KEY)])
        module = _apply(blade, state="absent", access_key=None, secret=None)
        assert _changed(module) is True

    def test_absent_credential_is_unchanged(self):
        blade = _blade(creds=[("target1/cred2", KEY)])
        assert _changed(_apply(blade, state="absent")) is False
        _no_writes(blade)

    def test_delete_refused_by_the_array(self):
        blade = _blade(creds=[("target1/cred1", KEY)])
        blade.delete_object_store_remote_credentials.side_effect = lambda **kw: _error(
            NOT_PERMITTED
        )
        assert _failure(_apply(blade, state="absent")) == (
            "Failed to delete remote credential target1/cred1. "
            "Error: Operation not permitted."
        )


class TestTarget:
    """The target is a connected array or an S3 target, found by its name"""

    def test_unknown_target(self):
        blade = _blade()
        assert _failure(_apply(blade, target="target9")) == (
            "Selected target target9 is not connected, "
            "or is not visible to this user."
        )
        _no_writes(blade)
        blade.get_object_store_remote_credentials.assert_not_called()

    def test_unknown_target_in_check_mode(self):
        blade = _blade()
        module = _apply(blade, target="target9", check_mode=True)
        assert "Selected target target9 is not connected" in _failure(module)

    def test_unknown_target_is_asked_for_by_name_only_for_absent(self):
        blade = _blade()
        _apply(blade, target="target9")
        _apply(blade, target="target9", check_mode=True)
        assert blade.get_array_connections.call_args_list == [call(), call()]
        assert blade.get_targets.call_args_list == [call(), call()]

    def test_incompatible_array_connection_is_not_connected(self):
        blade = _blade(connections=[("arrayb", "10.10.10.30", "incompatible")])
        module = _apply(blade, target="arrayb")
        assert "Selected target arrayb is not connected" in _failure(module)
        _no_writes(blade)

    def test_partially_connected_array_is_connected(self):
        blade = _blade(connections=[("arrayb", "10.10.10.30", "partially_connected")])
        assert _changed(_apply(blade, target="arrayb")) is True

    def test_connecting_target_is_connected(self):
        blade = _blade(targets=[("target1", "connecting")])
        assert _changed(_apply(blade)) is True

    def test_target_in_another_letter_case(self):
        """The array matches names without regard to case."""
        blade = _blade()
        assert _changed(_apply(blade, target="TARGET1")) is True
        assert _changed(_apply(blade, target="Target1")) is False
        blade.post_object_store_remote_credentials.assert_called_once_with(
            names=["target1/cred1"], remote_credentials=BODY
        )
        assert _stored(blade) == {"target1/cred1": KEY}

    def test_stored_target_name_in_upper_case(self):
        blade = _blade(targets=[("S3-West", "connected")])
        assert _changed(_apply(blade, target="s3-west")) is True
        blade.post_object_store_remote_credentials.assert_called_once_with(
            names=["S3-West/cred1"], remote_credentials=BODY
        )

    def test_connected_array_in_another_letter_case(self):
        blade = _blade(creds=[("arrayb/cred1", OTHER_KEY)])
        assert _changed(_apply(blade, target="ArrayB")) is True
        blade.patch_object_store_remote_credentials.assert_called_once_with(
            names=["arrayb/cred1"], remote_credentials=BODY
        )

    def test_connected_array_by_its_management_address(self):
        """The credential is kept under the name of the array."""
        blade = _blade()
        assert _changed(_apply(blade, target="10.10.10.30")) is True
        assert _changed(_apply(blade, target="10.10.10.30")) is False
        blade.post_object_store_remote_credentials.assert_called_once_with(
            names=["arrayb/cred1"], remote_credentials=BODY
        )
        assert _stored(blade) == {"arrayb/cred1": KEY}

    def test_delete_by_the_management_address(self):
        blade = _blade(creds=[("arrayb/cred1", KEY)])
        assert _changed(_apply(blade, target="10.10.10.30", state="absent")) is True
        blade.delete_object_store_remote_credentials.assert_called_once_with(
            names=["arrayb/cred1"]
        )

    def test_array_connection_without_a_remote_name_is_skipped(self):
        """remote is optional in the SDK model."""
        blade = _blade()
        nameless = _connection(None, "10.10.10.40", "connecting")
        nameless.remote = None
        blade.get_array_connections.side_effect = lambda **kw: _valid(
            [nameless, _connection("arrayb", "10.10.10.30", "connected")]
        )
        assert _changed(_apply(blade, target="arrayb")) is True
        assert _stored(blade) == {"arrayb/cred1": KEY}

    def test_realm_prefix_on_the_target(self):
        """The prefix goes on the name; a target has none."""
        blade = _blade()
        module = _apply(blade, target="realm1::target1")
        assert _failure(module) == (
            "Selected target realm1::target1 is not connected, "
            "or is not visible to this user. The name of a target has no realm "
            "prefix: for a remote credential in a realm give name as realm::name."
        )
        _no_writes(blade)

    def test_realm_prefix_on_the_target_in_check_mode(self):
        blade = _blade()
        module = _apply(blade, target="realm1::target1", check_mode=True)
        assert "has no realm prefix" in _failure(module)


class TestAbsentWithoutTarget:
    """state=absent for a target the array reports as not existing"""

    def test_unknown_target_is_unchanged_with_a_message(self):
        blade = _blade(creds=[("target1/cred1", KEY)])
        module = _apply(blade, target="target9", state="absent")
        assert _unchanged_message(module) == _no_target("target9")
        _no_writes(blade)
        assert _stored(blade) == {"target1/cred1": KEY}

    def test_check_mode_agrees_with_the_real_run(self):
        blade = _blade()
        module = _apply(blade, target="target9", state="absent", check_mode=True)
        assert _unchanged_message(module) == _no_target("target9")
        _no_writes(blade)

    def test_the_array_is_asked_for_the_target_by_name(self):
        blade = _blade()
        _apply(blade, target="target9", state="absent")
        assert blade.get_array_connections.call_args_list == [
            call(),
            call(remote_names=["target9"]),
        ]
        assert blade.get_targets.call_args_list == [call(), call(names=["target9"])]

    def test_the_array_is_asked_for_the_credential_as_well(self):
        blade = _blade()
        for check_mode in (True, False):
            _apply(
                blade,
                name="realm1::cred1",
                target="target9",
                state="absent",
                check_mode=check_mode,
            )
        assert blade.get_object_store_remote_credentials.call_args_list == [
            call(names=["target9/realm1::cred1"]),
            call(names=["target9/realm1::cred1"]),
        ]

    def test_credential_the_array_shows_is_not_reported_absent(self):
        """Not seen on an array: a credential without a target that is shown.

        The task must not end as "nothing to delete" while the array answers
        with the credential, so it fails as it does without this rule.
        """
        blade = _blade(creds=[("target9/cred1", KEY)])
        for check_mode in (True, False):
            module = _apply(
                blade, target="target9", state="absent", check_mode=check_mode
            )
            assert _failure(module) == (
                "Selected target target9 is not connected, "
                "or is not visible to this user."
            )
        _no_writes(blade)
        assert _stored(blade) == {"target9/cred1": KEY}

    def test_refused_read_of_the_credential(self):
        blade = _blade()
        blade.get_object_store_remote_credentials.side_effect = lambda **kw: _error(
            NOT_PERMITTED
        )
        for check_mode in (True, False):
            module = _apply(
                blade, target="target9", state="absent", check_mode=check_mode
            )
            assert _failure(module) == (
                "Failed to get remote credential target9/cred1. "
                "Error: Operation not permitted."
            )

    def test_target_that_is_not_one_name_is_unchanged_with_a_warning(self):
        """A list, a pattern or an empty name is the name of no target, so
        there is no credential to delete: the array is not asked."""
        blade = _blade(creds=[("target1/cred1", KEY)])
        for target, reason in (
            ("target8,target9", LIST_OR_PATTERN),
            ("target1,target9", LIST_OR_PATTERN),
            ("target1,", LIST_OR_PATTERN),
            ("target9*", LIST_OR_PATTERN),
            ("target1*", LIST_OR_PATTERN),
            ("*", LIST_OR_PATTERN),
            (" ", "it is empty"),
            ("", "it is empty"),
        ):
            for check_mode in (True, False):
                module = _apply(
                    blade, target=target, state="absent", check_mode=check_mode
                )
                assert _unchanged_message(module) is None
                module.warn.assert_called_once_with(
                    "target {0!r} is not the name of one object: {1}. "
                    "Nothing was removed.".format(target, reason)
                )
                module.login.assert_not_called()
        _not_asked(blade)
        assert _stored(blade) == {"target1/cred1": KEY}

    def test_target_that_is_not_one_name_still_fails_for_present(self):
        blade = _blade(creds=[("target1/cred1", KEY)])
        for target in ("target1,target9", "target1*", " ", ""):
            for check_mode in (True, False):
                module = _apply(blade, target=target, check_mode=check_mode)
                assert _failure(module) == (
                    "Selected target {0} is not connected, "
                    "or is not visible to this user.".format(target)
                )
                module.warn.assert_not_called()
        _no_writes(blade)
        assert _stored(blade) == {"target1/cred1": KEY}

    def test_blanks_around_the_target_are_ignored(self):
        """The array ignores them, so the credential of that target is deleted."""
        blade = _blade(creds=[("target1/cred1", KEY), ("target2/cred1", KEY)])
        module = _apply(blade, target=" Target1 ", name=" cred1 ", state="absent")
        assert _changed(module) is True
        module.warn.assert_not_called()
        blade.delete_object_store_remote_credentials.assert_called_once_with(
            names=["target1/cred1"]
        )
        assert _stored(blade) == {"target2/cred1": KEY}

    def test_needs_no_keys(self):
        blade = _blade()
        module = _apply(
            blade, target="target9", state="absent", access_key=None, secret=None
        )
        assert _unchanged_message(module) == _no_target("target9")

    def test_teardown_can_run_again_after_the_target_is_deleted(self):
        blade = _blade(creds=[("target1/cred1", KEY)])
        assert _changed(_apply(blade, state="absent")) is True
        module = _apply(blade, state="absent")
        assert _unchanged_message(module) is None
        blade.targets.remove(("target1", "connecting"))
        module = _apply(blade, state="absent")
        assert _unchanged_message(module) == _no_target("target1")
        blade.delete_object_store_remote_credentials.assert_called_once_with(
            names=["target1/cred1"]
        )

    def test_message_names_the_target_as_given(self):
        blade = _blade()
        module = _apply(blade, target="Target9", state="absent")
        assert _unchanged_message(module) == _no_target("Target9")

    def test_unknown_management_address(self):
        blade = _blade()
        module = _apply(blade, target="10.10.10.99", state="absent")
        assert _unchanged_message(module) == _no_target("10.10.10.99")

    def test_credential_in_a_realm(self):
        blade = _blade(creds=[("target1/realm1::cred1", KEY)])
        module = _apply(blade, name="realm1::cred1", target="target9", state="absent")
        assert _unchanged_message(module) == _no_target("target9", "realm1::cred1")
        assert _stored(blade) == {"target1/realm1::cred1": KEY}

    def test_realm_prefix_on_the_target(self):
        """The array has no target of that name; the message says why."""
        blade = _blade(creds=[("target1/realm1::cred1", KEY)])
        for check_mode in (True, False):
            module = _apply(
                blade, target="realm1::target1", state="absent", check_mode=check_mode
            )
            assert _unchanged_message(module) == (
                _no_target("realm1::target1") + " The name of a target has no "
                "realm prefix: for a remote credential in a realm give name as "
                "realm::name."
            )
        _no_writes(blade)
        assert _stored(blade) == {"target1/realm1::cred1": KEY}

    def test_present_still_fails(self):
        blade = _blade()
        for check_mode in (True, False):
            module = _apply(blade, target="target9", check_mode=check_mode)
            assert _failure(module) == (
                "Selected target target9 is not connected, "
                "or is not visible to this user."
            )
        _no_writes(blade)

    def test_credential_of_an_array_connection_that_is_not_connected_is_deleted(self):
        """The connection exists, so its credential is read and deleted."""
        for target in ("arrayb", "ARRAYB", "10.10.10.30"):
            blade = _blade(
                creds=[("arrayb/cred1", KEY), ("target1/cred1", KEY)],
                connections=[("arrayb", "10.10.10.30", "incompatible")],
            )
            module = _apply(blade, target=target, state="absent", check_mode=True)
            assert _changed(module) is True
            _no_writes(blade)
            module = _apply(blade, target=target, state="absent")
            assert _changed(module) is True
            blade.delete_object_store_remote_credentials.assert_called_once_with(
                names=["arrayb/cred1"]
            )
            assert _stored(blade) == {"target1/cred1": KEY}
            module = _apply(blade, target=target, state="absent")
            assert _unchanged_message(module) is None

    def test_credential_of_a_target_that_is_not_connected_is_deleted(self):
        for target in ("target3", "Target3", " target3 "):
            blade = _blade(
                creds=[("target3/cred1", KEY), ("target1/cred1", KEY)],
                targets=TARGETS + (("target3", "unhealthy"),),
            )
            module = _apply(blade, target=target, state="absent", check_mode=True)
            assert _changed(module) is True
            _no_writes(blade)
            module = _apply(blade, target=target, state="absent")
            assert _changed(module) is True
            blade.delete_object_store_remote_credentials.assert_called_once_with(
                names=["target3/cred1"]
            )
            assert _stored(blade) == {"target1/cred1": KEY}

    def test_target_that_is_not_connected_without_the_credential_is_unchanged(self):
        """Nothing to delete is no failure, whatever the state of the target."""
        blade = _blade(
            creds=[("target1/cred1", KEY), ("arrayb/cred2", KEY)],
            connections=[("arrayb", "10.10.10.30", "incompatible")],
            targets=TARGETS + (("target3", "unhealthy"),),
        )
        for target in ("arrayb", "10.10.10.30", "target3"):
            for check_mode in (True, False):
                module = _apply(
                    blade, target=target, state="absent", check_mode=check_mode
                )
                assert _unchanged_message(module) is None
                module.warn.assert_not_called()
        _no_writes(blade)
        assert _stored(blade) == {"target1/cred1": KEY, "arrayb/cred2": KEY}

    def test_target_that_is_not_connected_is_not_asked_for_by_name(self):
        blade = _blade(targets=TARGETS + (("target3", "unhealthy"),))
        _apply(blade, target="target3", state="absent")
        assert blade.get_array_connections.call_args_list == [call()]
        assert blade.get_targets.call_args_list == [call()]
        blade.get_object_store_remote_credentials.assert_called_once_with(
            names=["target3/cred1"]
        )

    def test_refused_delete_for_a_target_that_is_not_connected(self):
        """The array decides whether such a credential can be deleted."""
        blade = _blade(
            creds=[("arrayb/cred1", KEY)],
            connections=[("arrayb", "10.10.10.30", "incompatible")],
        )
        blade.delete_object_store_remote_credentials.side_effect = lambda **kw: _error(
            NOT_PERMITTED
        )
        module = _apply(blade, target="arrayb", state="absent")
        assert _failure(module) == (
            "Failed to delete remote credential arrayb/cred1. "
            "Error: Operation not permitted."
        )

    def test_target_that_is_not_connected_still_fails_for_present(self):
        blade = _blade(
            creds=[("target3/cred1", OTHER_KEY)],
            targets=TARGETS + (("target3", "unhealthy"),),
        )
        for check_mode in (True, False):
            module = _apply(blade, target="target3", check_mode=check_mode)
            assert _failure(module) == (
                "Selected target target3 is not connected, "
                "or is not visible to this user."
            )
        _no_writes(blade)
        blade.get_object_store_remote_credentials.assert_not_called()

    def test_array_connection_that_is_not_connected_is_not_asked_for_again(self):
        blade = _blade(connections=[("arrayb", "10.10.10.30", "incompatible")])
        _apply(blade, target="10.10.10.30", state="absent")
        assert blade.get_array_connections.call_args_list == [call()]
        assert blade.get_targets.call_args_list == [call()]

    def test_refused_read_of_the_array_connection_by_name(self):
        blade = _blade()
        listed = blade.get_array_connections.side_effect
        blade.get_array_connections.side_effect = lambda **kw: (
            _error(NOT_PERMITTED) if kw else listed()
        )
        for check_mode in (True, False):
            module = _apply(
                blade, target="target9", state="absent", check_mode=check_mode
            )
            assert _failure(module) == (
                "Failed to get array connection target9. "
                "Error: Operation not permitted."
            )

    def test_refused_read_of_the_target_by_name(self):
        blade = _blade()
        listed = blade.get_targets.side_effect
        blade.get_targets.side_effect = lambda **kw: (
            _error(NOT_PERMITTED) if kw else listed()
        )
        for check_mode in (True, False):
            module = _apply(
                blade, target="target9", state="absent", check_mode=check_mode
            )
            assert _failure(module) == (
                "Failed to get target target9. Error: Operation not permitted."
            )

    def test_fleet_context_on_the_reads_by_name(self):
        blade = _blade()
        module = _apply(blade, target="target9", state="absent", context="fb-east")
        assert _unchanged_message(module) == _no_target("target9")
        assert blade.get_array_connections.call_args_list == [
            call(context_names=["fb-east"]),
            call(remote_names=["target9"], context_names=["fb-east"]),
        ]
        assert blade.get_targets.call_args_list == [
            call(context_names=["fb-east"]),
            call(names=["target9"], context_names=["fb-east"]),
        ]
        blade.get_object_store_remote_credentials.assert_called_once_with(
            names=["target9/cred1"], context_names=["fb-east"]
        )

    def test_no_fleet_context_before_rest_2_17(self):
        # a context that names the array itself: the task is carried out on it
        blade = _blade()
        module = _apply(
            blade,
            target="target9",
            state="absent",
            context=LOCAL,
            api_version="2.16",
        )
        assert _unchanged_message(module) == _no_target("target9")
        assert blade.get_array_connections.call_args_list == [
            call(),
            call(remote_names=["target9"]),
        ]
        assert blade.get_targets.call_args_list == [call(), call(names=["target9"])]
        blade.get_object_store_remote_credentials.assert_called_once_with(
            names=["target9/cred1"]
        )

    def test_state_documents_the_rule(self):
        documentation = yaml.safe_load(purefb_remote_cred.DOCUMENTATION)
        state = " ".join(documentation["options"]["state"]["description"])
        assert "no array connection and no target of that name" in state
        assert "and no such credential" in state
        assert "names the target" in state
        assert "With C(present) a I(target) that exists but is not connected" in state
        assert "is deleted when the array shows it" in state
        assert "is empty or holds a comma or C(*)" in state
        assert "reports no change with a warning" in state

    def test_state_documents_what_a_realm_scoped_administrator_is_answered(self):
        documentation = yaml.safe_load(purefb_remote_cred.DOCUMENTATION)
        state = " ".join(documentation["options"]["state"]["description"])
        assert "a target that is not shared with its realm" in state
        assert "given by its management address" in state
        assert "cannot tell these from a target that does not exist" in state
        assert "Nothing is deleted" in state
        description = " ".join(documentation["description"])
        assert "a I(target) that does not exist is not a failure" in description


class TestOneName:
    """name is the name of one credential, never a list or a pattern"""

    CREDS = (
        ("target1/cred1", KEY),
        ("target1/cred2", OTHER_KEY),
        ("target1/realm1::cred1", OTHER_KEY),
        ("target2/cred1", OTHER_KEY),
    )
    LIST = "cred1,target2/cred1"

    @staticmethod
    def _refusal(name):
        return (
            "Remote credential name {0} is not the name of one credential: "
            "the array reads a comma as the separator of a list of names and "
            "* as a pattern.".format(name)
        )

    def test_the_array_reads_a_list_and_a_pattern(self):
        """What the refusal protects from: one read, several credentials."""
        blade = _blade(creds=self.CREDS)
        read = blade.get_object_store_remote_credentials
        assert [c.name for c in read(names=["target1/" + self.LIST]).items] == [
            "target1/cred1",
            "target2/cred1",
        ]
        assert [c.name for c in read(names=["target1/*"]).items] == [
            "target1/cred1",
            "target1/cred2",
            "target1/realm1::cred1",
        ]
        assert read(names=["target1/nope*"]).errors[0].message == NO_MATCH
        assert read(names=["target1/nope,target1/cred1"]).errors[0].message == ABSENT

    @staticmethod
    def _no_name(option, value, reason=LIST_OR_PATTERN):
        return (
            "{0} {1!r} is not the name of one object: {2}. "
            "Nothing was removed.".format(option, value, reason)
        )

    def test_module_runs_with_the_name_helpers_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        for helper in (
            "absent_unless_one_object_name",
            "one_object_name",
            "fail_if_realm_is_not_shown",
        ):
            assert getattr(sys.modules[MOD], helper) is getattr(real_common, helper)

    def test_list_of_names_deletes_nothing(self):
        """No credential has such a name: state absent has nothing to delete
        and the array is not asked, in check mode as in a real run."""
        blade = _blade(creds=self.CREDS)
        for name in (self.LIST, "cred1,cred2", "cred1,", ",cred1", "cred1,nope"):
            for check_mode in (True, False):
                module = _apply(blade, name=name, state="absent", check_mode=check_mode)
                assert _unchanged_message(module) is None
                module.warn.assert_called_once_with(self._no_name("name", name))
                module.login.assert_not_called()
        _not_asked(blade)
        assert _stored(blade) == dict(self.CREDS)

    def test_list_of_names_in_a_realm_deletes_nothing(self):
        """The parts of realm::name are looked at one by one."""
        blade = _blade(creds=self.CREDS)
        for name, option, part in (
            ("realm1::cred1,cred2", "name", "cred1,cred2"),
            ("realm1,realm2::cred1", "realm of name", "realm1,realm2"),
            ("realm*::cred1", "realm of name", "realm*"),
        ):
            for check_mode in (True, False):
                module = _apply(blade, name=name, state="absent", check_mode=check_mode)
                assert _unchanged_message(module) is None
                module.warn.assert_called_once_with(self._no_name(option, part))
        _not_asked(blade)
        assert _stored(blade) == dict(self.CREDS)

    def test_name_with_an_empty_part_deletes_nothing(self):
        blade = _blade(creds=self.CREDS)
        for name, option, part in (
            ("", "name", ""),
            ("  ", "name", "  "),
            ("realm1::", "name", ""),
            ("realm1:: ", "name", " "),
            ("::cred1", "realm of name", ""),
        ):
            for check_mode in (True, False):
                module = _apply(blade, name=name, state="absent", check_mode=check_mode)
                assert _unchanged_message(module) is None
                module.warn.assert_called_once_with(
                    self._no_name(option, part, "it is empty")
                )
        _not_asked(blade)
        assert _stored(blade) == dict(self.CREDS)

    def test_name_in_another_letter_case_is_deleted_under_the_stored_name(self):
        blade = _blade(creds=self.CREDS)
        module = _apply(blade, name=" Realm1::CRED1 ", state="absent")
        assert _changed(module) is True
        module.warn.assert_not_called()
        blade.delete_object_store_remote_credentials.assert_called_once_with(
            names=["target1/realm1::cred1"]
        )
        stored = dict(self.CREDS)
        del stored["target1/realm1::cred1"]
        assert _stored(blade) == stored

    def test_list_of_names_is_not_compared_by_its_first_credential(self):
        """target1/cred1 has the key of the task, target2/cred1 has not."""
        blade = _blade(creds=self.CREDS)
        module = _apply(blade, name=self.LIST)
        assert _failure(module) == self._refusal(self.LIST)
        _not_asked(blade)

    def test_list_of_names_is_refused_with_force(self):
        blade = _blade(creds=self.CREDS)
        module = _apply(blade, name=self.LIST, force=True)
        assert _failure(module) == self._refusal(self.LIST)
        _not_asked(blade)
        assert _stored(blade) == dict(self.CREDS)

    def test_list_of_new_names_is_refused(self):
        blade = _blade()
        module = _apply(blade, name="cred1,cred2", check_mode=True)
        assert _failure(module) == self._refusal("cred1,cred2")
        _not_asked(blade)

    def test_pattern_deletes_nothing(self):
        """Also a pattern that matches one credential names none."""
        blade = _blade(creds=self.CREDS)
        for name, part in (
            ("*", "*"),
            ("cred*", "cred*"),
            ("cred2*", "cred2*"),
            ("realm1::*", "*"),
        ):
            for check_mode in (True, False):
                module = _apply(blade, name=name, state="absent", check_mode=check_mode)
                assert _unchanged_message(module) is None
                module.warn.assert_called_once_with(self._no_name("name", part))
                module.login.assert_not_called()
        _not_asked(blade)
        assert _stored(blade) == dict(self.CREDS)

    def test_pattern_is_refused_for_present(self):
        blade = _blade(creds=self.CREDS)
        module = _apply(blade, name="cred*", force=True)
        assert _failure(module) == self._refusal("cred*")
        _not_asked(blade)
        assert _stored(blade) == dict(self.CREDS)

    def test_pattern_without_a_match_deletes_nothing(self):
        blade = _blade(creds=self.CREDS)
        module = _apply(blade, name="nope*", state="absent")
        assert _unchanged_message(module) is None
        module.warn.assert_called_once_with(self._no_name("name", "nope*"))
        _not_asked(blade)

    def test_only_a_removing_task_is_settled_by_its_name(self):
        blade = _blade(creds=self.CREDS)
        for name in (self.LIST, "cred*", "*"):
            module = _apply(blade, name=name, check_mode=True)
            assert _failure(module) == self._refusal(name)
            module.warn.assert_not_called()
        _not_asked(blade)

    def test_name_documents_the_refusal(self):
        options = yaml.safe_load(purefb_remote_cred.DOCUMENTATION)["options"]
        description = " ".join(options["name"]["description"])
        assert "A task manages one credential" in description
        assert "comma" in description
        assert "C(*)" in description
        assert "refused with I(state=present)" in description


class TestRealm:
    """A credential in a realm is named realm::name; the target is shared"""

    def test_create_then_unchanged(self):
        blade = _blade()
        assert _changed(_apply(blade, name="realm1::cred1")) is True
        assert _changed(_apply(blade, name="realm1::cred1")) is False
        blade.post_object_store_remote_credentials.assert_called_once_with(
            names=["target1/realm1::cred1"], remote_credentials=BODY
        )

    def test_create_check_mode_sends_nothing(self):
        blade = _blade()
        module = _apply(blade, name="realm1::cred1", check_mode=True)
        assert _changed(module) is True
        _no_writes(blade)

    def test_namesakes_in_other_scopes_are_untouched(self):
        blade = _blade(
            creds=[("target1/cred1", OTHER_KEY), ("target1/realm2::cred1", OTHER_KEY)]
        )
        assert _changed(_apply(blade, name="realm1::cred1")) is True
        assert _stored(blade) == {
            "target1/cred1": OTHER_KEY,
            "target1/realm1::cred1": KEY,
            "target1/realm2::cred1": OTHER_KEY,
        }

    def test_update_changes_only_the_realm_credential(self):
        blade = _blade(
            creds=[("target1/cred1", OTHER_KEY), ("target1/realm1::cred1", OTHER_KEY)]
        )
        assert _changed(_apply(blade, name="realm1::cred1")) is True
        assert _changed(_apply(blade, name="realm1::cred1")) is False
        blade.patch_object_store_remote_credentials.assert_called_once_with(
            names=["target1/realm1::cred1"], remote_credentials=BODY
        )
        assert _stored(blade) == {
            "target1/cred1": OTHER_KEY,
            "target1/realm1::cred1": KEY,
        }

    def test_bare_name_changes_only_the_array_level_credential(self):
        blade = _blade(
            creds=[("target1/cred1", OTHER_KEY), ("target1/realm1::cred1", OTHER_KEY)]
        )
        assert _changed(_apply(blade)) is True
        assert _stored(blade) == {
            "target1/cred1": KEY,
            "target1/realm1::cred1": OTHER_KEY,
        }

    def test_bare_name_is_not_completed_with_a_realm(self):
        """Only a realm credential exists: the bare name is a new credential."""
        blade = _blade(creds=[("target1/realm1::cred1", KEY)])
        assert _changed(_apply(blade)) is True
        blade.post_object_store_remote_credentials.assert_called_once_with(
            names=["target1/cred1"], remote_credentials=BODY
        )

    def test_delete_then_unchanged(self):
        blade = _blade(creds=[("target1/cred1", KEY), ("target1/realm1::cred1", KEY)])
        module = _apply(blade, name="realm1::cred1", state="absent")
        assert _changed(module) is True
        module = _apply(blade, name="realm1::cred1", state="absent")
        assert _changed(module) is False
        blade.delete_object_store_remote_credentials.assert_called_once_with(
            names=["target1/realm1::cred1"]
        )
        assert _stored(blade) == {"target1/cred1": KEY}

    def test_absent_with_the_bare_name_keeps_the_realm_credential(self):
        blade = _blade(creds=[("target1/realm1::cred1", KEY)])
        assert _changed(_apply(blade, state="absent")) is False
        _no_writes(blade)

    def test_target_that_is_not_shared_with_the_realm(self):
        blade = _blade()
        module = _apply(blade, name="realm1::cred1", target="target2")
        assert _failure(module) == (
            "Failed to create remote credential target2/realm1::cred1. "
            "Error: Target 'target2' is not shared into realm 'realm1'."
        )

    def test_realm_that_does_not_exist(self):
        blade = _blade()
        module = _apply(blade, name="norealm::cred1")
        assert _failure(module) == (
            "Failed to create remote credential target1/norealm::cred1. "
            "Error: Realm does not exist."
        )

    def test_absent_in_a_realm_that_does_not_exist_is_unchanged(self):
        blade = _blade()
        module = _apply(blade, name="norealm::cred1", state="absent")
        assert _changed(module) is False

    def test_unknown_target_names_the_share(self):
        blade = _blade()
        module = _apply(blade, name="realm1::cred1", target="target9")
        assert _failure(module) == (
            "Selected target target9 is not connected, "
            "or is not visible to this user. A remote credential in a realm "
            "needs an S3 target that is shared with the realm."
        )
        _no_writes(blade)


class TestRealmScopedAdministrator:
    """An administrator whose management access is limited to realm1"""

    def test_qualified_name_works_for_the_whole_lifecycle(self):
        blade = _blade(realm_admin="realm1")
        assert _changed(_apply(blade, name="realm1::cred1")) is True
        assert _changed(_apply(blade, name="realm1::cred1")) is False
        module = _apply(blade, name="realm1::cred1", access_key=OTHER_KEY)
        assert _changed(module) is True
        assert _stored(blade) == {"target1/realm1::cred1": OTHER_KEY}
        module = _apply(blade, name="realm1::cred1", state="absent")
        assert _changed(module) is True
        module = _apply(blade, name="realm1::cred1", state="absent")
        assert _changed(module) is False

    def test_refused_fleet_read_adds_no_context(self):
        blade = _blade(realm_admin="realm1")
        _apply(blade, name="realm1::cred1")
        blade.get_arrays.assert_not_called()
        blade.post_object_store_remote_credentials.assert_called_once_with(
            names=["target1/realm1::cred1"], remote_credentials=BODY
        )

    def test_bare_name_is_refused_by_the_array(self):
        """The name is sent as given, never completed with the realm."""
        blade = _blade(realm_admin="realm1")
        assert _failure(_apply(blade)) == (
            "Failed to create remote credential target1/cred1. "
            "Error: Operation not permitted."
        )
        blade.post_object_store_remote_credentials.assert_called_once_with(
            names=["target1/cred1"], remote_credentials=BODY
        )

    def test_bare_leaf_of_a_realm_credential_is_not_resolved(self):
        blade = _blade(creds=[("target1/realm1::cred1", KEY)], realm_admin="realm1")
        module = _apply(blade, access_key=OTHER_KEY)
        assert "Operation not permitted." in _failure(module)
        assert _stored(blade) == {"target1/realm1::cred1": KEY}

    def test_absent_with_a_bare_name_is_unchanged(self):
        blade = _blade(creds=[("target1/cred1", KEY)], realm_admin="realm1")
        assert _changed(_apply(blade, state="absent")) is False
        assert _stored(blade) == {"target1/cred1": KEY}

    def test_target_that_is_not_shared_is_not_visible(self):
        blade = _blade(realm_admin="realm1")
        module = _apply(blade, name="realm1::cred1", target="target2")
        assert _failure(module) == (
            "Selected target target2 is not connected, "
            "or is not visible to this user. A remote credential in a realm "
            "needs an S3 target that is shared with the realm."
        )
        _no_writes(blade)

    def test_connected_array_is_not_visible(self):
        blade = _blade(realm_admin="realm1")
        module = _apply(blade, name="realm1::cred1", target="arrayb")
        assert "is not visible to this user" in _failure(module)
        _no_writes(blade)

    def test_absent_on_a_target_that_does_not_exist(self):
        blade = _blade(realm_admin="realm1")
        for name in ("realm1::cred1", "cred1"):
            for check_mode in (True, False):
                module = _apply(
                    blade,
                    name=name,
                    target="target9",
                    state="absent",
                    check_mode=check_mode,
                )
                assert _unchanged_message(module) == _no_target("target9", name)
        _no_writes(blade)

    def test_absent_on_a_target_that_is_not_shared(self):
        """The array reports such a target, and its credentials, as not existing."""
        blade = _blade(creds=[("target2/cred1", KEY)], realm_admin="realm1")
        for name in ("realm1::cred1", "cred1"):
            for check_mode in (True, False):
                module = _apply(
                    blade,
                    name=name,
                    target="target2",
                    state="absent",
                    check_mode=check_mode,
                )
                assert _unchanged_message(module) == _no_target("target2", name)
        _no_writes(blade)
        assert _stored(blade) == {"target2/cred1": KEY}

    def test_absent_on_a_credential_shown_without_its_target(self):
        """Not seen on an array: the credential is shown, its target is not.

        The array's answer for the credential decides, so the task fails.
        """
        blade = _blade(creds=[("target2/realm1::cred1", KEY)], realm_admin="realm1")
        for check_mode in (True, False):
            module = _apply(
                blade,
                name="realm1::cred1",
                target="target2",
                state="absent",
                check_mode=check_mode,
            )
            assert _failure(module) == (
                "Selected target target2 is not connected, "
                "or is not visible to this user. A remote credential in a realm "
                "needs an S3 target that is shared with the realm."
            )
        _no_writes(blade)
        assert _stored(blade) == {"target2/realm1::cred1": KEY}

    def test_absent_on_the_connected_array_by_its_management_address(self):
        """An address is no name: the array answers "does not exist" for it."""
        blade = _blade(creds=[("arrayb/cred1", KEY)], realm_admin="realm1")
        module = _apply(blade, target="10.10.10.30", state="absent", check_mode=True)
        assert _unchanged_message(module) == _no_target("10.10.10.30")
        _no_writes(blade)
        assert _stored(blade) == {"arrayb/cred1": KEY}

    def test_absent_on_the_connected_array_still_fails(self):
        """Asked by name the array answers 200 and no item, not "does not exist"."""
        blade = _blade(creds=[("arrayb/cred1", KEY)], realm_admin="realm1")
        for check_mode in (True, False):
            module = _apply(
                blade,
                name="realm1::cred1",
                target="arrayb",
                state="absent",
                check_mode=check_mode,
            )
            assert _failure(module) == (
                "Selected target arrayb is not connected, "
                "or is not visible to this user. A remote credential in a realm "
                "needs an S3 target that is shared with the realm."
            )
        assert blade.get_array_connections.call_args_list[-1] == call(
            remote_names=["arrayb"]
        )
        _no_writes(blade)


def _realm_on_array(name="realm1::cred1", target="arrayb"):
    return (
        "Remote credential {0} is in a realm and target {1} is a connected "
        "array: the array does not create a remote credential in a realm for "
        "an array connection. A remote credential in a realm needs an S3 "
        "target that is shared with the realm.".format(name, target)
    )


class TestRealmCredentialOnAConnectedArray:
    """The array creates no credential in a realm for an array connection

    It answers such a request with "Remote credentials using an array
    connection cannot be created in a realm scope." The names of the task
    say so once the target is resolved, so a new credential fails before
    the check-mode exit and before anything is sent.
    """

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("target", ["arrayb", "ARRAYB", "10.10.10.30"])
    def test_new_credential_fails_and_sends_nothing(self, target, check_mode):
        blade = _blade()
        module = _apply(
            blade, name="realm1::cred1", target=target, check_mode=check_mode
        )
        assert _failure(module) == _realm_on_array()
        _no_writes(blade)
        assert _stored(blade) == {}

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("status", ["connecting", "partially_connected"])
    def test_every_status_that_counts_as_connected(self, status, check_mode):
        blade = _blade(connections=[("arrayb", "10.10.10.30", status)])
        module = _apply(
            blade, name="realm1::cred1", target="arrayb", check_mode=check_mode
        )
        assert _failure(module) == _realm_on_array()
        _no_writes(blade)

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_reads_are_those_of_a_create(self, check_mode):
        """The task fails once the credential was looked for and not found."""
        blade = _blade()
        module = _apply(
            blade, name="realm1::cred1", target="arrayb", check_mode=check_mode
        )
        assert _failure(module) == _realm_on_array()
        blade.get_array_connections.assert_called_once_with()
        blade.get_targets.assert_not_called()
        blade.get_object_store_remote_credentials.assert_called_once_with(
            names=["arrayb/realm1::cred1"]
        )
        blade.get_realms.assert_not_called()
        _no_writes(blade)

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_realm_is_not_looked_up(self, check_mode):
        """The realm part of the name decides, whether the realm exists or not."""
        blade = _blade()
        module = _apply(
            blade, name="norealm::cred1", target="arrayb", check_mode=check_mode
        )
        assert _failure(module) == _realm_on_array(name="norealm::cred1")
        _no_writes(blade)

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_fleet_context(self, check_mode):
        blade = _blade()
        module = _apply(
            blade,
            name="realm1::cred1",
            target="arrayb",
            context="fb-other",
            check_mode=check_mode,
        )
        assert _failure(module) == _realm_on_array()
        blade.get_array_connections.assert_called_once_with(context_names=["fb-other"])
        _no_writes(blade)

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_realm_administrator_who_is_shown_the_array_connection(self, check_mode):
        """The realm of the administrator has a realm connection: the array
        shows it the array connection, without an address."""
        blade = _blade(realm_admin="realm1", realm_connected=True)
        module = _apply(
            blade, name="realm1::cred1", target="arrayb", check_mode=check_mode
        )
        assert _failure(module) == _realm_on_array()
        module = _apply(
            blade, name="realm1::cred1", target="10.10.10.30", check_mode=check_mode
        )
        assert _failure(module) == (
            "Selected target 10.10.10.30 is not connected, "
            "or is not visible to this user. A remote credential in a realm "
            "needs an S3 target that is shared with the realm."
        )
        _no_writes(blade)

    def test_what_the_array_answers_to_such_a_request(self):
        """The stand-in refuses the request as the array does."""
        blade = _blade()
        answer = blade.post_object_store_remote_credentials(
            names=["arrayb/realm1::cred1"], remote_credentials=BODY
        )
        assert answer.status_code == 400
        assert answer.errors[0].message == REALM_ON_ARRAY_CONNECTION
        assert _stored(blade) == {}

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_array_level_credential_for_the_array_is_created(self, check_mode):
        """Regression: a name without a realm is not refused."""
        blade = _blade()
        module = _apply(blade, target="arrayb", check_mode=check_mode)
        assert _changed(module) is True
        if check_mode:
            _no_writes(blade)
        else:
            blade.post_object_store_remote_credentials.assert_called_once_with(
                names=["arrayb/cred1"], remote_credentials=BODY
            )

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_realm_credential_for_a_shared_s3_target_is_created(self, check_mode):
        """Regression: an S3 target is not an array connection."""
        blade = _blade()
        module = _apply(blade, name="realm1::cred1", check_mode=check_mode)
        assert _changed(module) is True
        if check_mode:
            _no_writes(blade)
        else:
            blade.post_object_store_remote_credentials.assert_called_once_with(
                names=["target1/realm1::cred1"], remote_credentials=BODY
            )

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_credential_that_exists_is_left_to_the_array(self, check_mode):
        """Not seen on an array, which refuses to create one: a credential in
        a realm that the array shows for an array connection is compared and
        updated as any other."""
        blade = _blade(creds=[("arrayb/realm1::cred1", KEY)])
        module = _apply(
            blade, name="realm1::cred1", target="arrayb", check_mode=check_mode
        )
        assert _changed(module) is False
        module = _apply(
            blade,
            name="realm1::cred1",
            target="arrayb",
            access_key=OTHER_KEY,
            check_mode=check_mode,
        )
        assert _changed(module) is True
        blade.post_object_store_remote_credentials.assert_not_called()
        if check_mode:
            _no_writes(blade)
        else:
            blade.patch_object_store_remote_credentials.assert_called_once_with(
                names=["arrayb/realm1::cred1"],
                remote_credentials={
                    "access_key_id": OTHER_KEY,
                    "secret_access_key": SECRET,
                },
            )

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_state_absent_is_not_refused(self, check_mode):
        blade = _blade(creds=[("arrayb/realm1::cred1", KEY)])
        module = _apply(
            blade,
            name="realm1::cred1",
            target="arrayb",
            state="absent",
            check_mode=check_mode,
        )
        assert _changed(module) is True
        blade = _blade()
        module = _apply(
            blade,
            name="realm1::cred1",
            target="arrayb",
            state="absent",
            check_mode=check_mode,
        )
        assert _changed(module) is False
        _no_writes(blade)

    def test_array_connection_that_is_not_connected_keeps_its_message(self):
        blade = _blade(connections=[("arrayb", "10.10.10.30", "incompatible")])
        module = _apply(blade, name="realm1::cred1", target="arrayb")
        assert _failure(module) == (
            "Selected target arrayb is not connected, "
            "or is not visible to this user. A remote credential in a realm "
            "needs an S3 target that is shared with the realm."
        )
        _no_writes(blade)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("api_version", ["2.19", "2.24", "2.31"])
    def test_every_rest_version_that_has_realms(self, api_version, check_mode):
        blade = _blade()
        module = _apply(
            blade,
            name="realm1::cred1",
            target="arrayb",
            api_version=api_version,
            check_mode=check_mode,
        )
        assert _failure(module) == _realm_on_array()
        _no_writes(blade)

    @pytest.mark.parametrize("target", ["arrayb", "ARRAYB", "10.10.10.30"])
    @pytest.mark.parametrize("api_version", ["2.15", "2.17", "2.18"])
    def test_array_without_realms_is_left_to_answer(self, api_version, target):
        """An array below REST 2.19 has no realms: a name with :: is sent to
        it as before and the answer is the array's."""
        blade = _blade()
        blade.post_object_store_remote_credentials.side_effect = lambda **kw: _error(
            OLDER_ARRAY_ANSWER
        )
        module = _apply(
            blade, name="realm1::cred1", target=target, api_version=api_version
        )
        assert _failure(module) == (
            "Failed to create remote credential arrayb/realm1::cred1. "
            "Error: " + OLDER_ARRAY_ANSWER
        )
        blade.post_object_store_remote_credentials.assert_called_once_with(
            names=["arrayb/realm1::cred1"], remote_credentials=BODY
        )
        blade.get_realms.assert_not_called()

    @pytest.mark.parametrize("api_version", ["2.15", "2.17", "2.18"])
    def test_array_without_realms_in_check_mode(self, api_version):
        blade = _blade()
        module = _apply(
            blade,
            name="realm1::cred1",
            target="arrayb",
            api_version=api_version,
            check_mode=True,
        )
        assert _changed(module) is True
        _no_writes(blade)

    def test_target_documents_the_rule(self):
        options = yaml.safe_load(purefb_remote_cred.DOCUMENTATION)["options"]
        description = " ".join(options["target"]["description"])
        assert (
            "Purity//FB 4.8.8 and 4.8.9 do not create a remote credential in a "
            "realm for a connected array." in description
        )
        assert "On an array that has realms (REST API 2.19 or later)" in description
        assert "fails before anything is sent, in check mode as well" in description
        # the rule is given for the versions it was seen on, not for every array
        assert "The array does not create a remote credential" not in description

    def test_target_documents_what_a_realm_administrator_is_shown(self):
        options = yaml.safe_load(purefb_remote_cred.DOCUMENTATION)["options"]
        description = " ".join(options["target"]["description"])
        assert (
            "A realm-scoped administrator sees only the S3 targets that are "
            "shared with its realm." in description
        )
        assert (
            "An administrator whose realm has a realm connection is shown the "
            "connected array as well, without its addresses." in description
        )


def _hidden(target, name="realm2::cred1", realm="realm2"):
    return (
        "Remote credential {0}/{1} cannot be looked up: realm {2} is not shown "
        "to the identity of this task.".format(target, name, realm)
    )


class TestAbsentInARealmThatIsNotShown:
    """state=absent for a credential the array reports as not existing

    The array gives that answer for a credential that is missing and for one
    of a realm outside the scope of the identity of the task. When the name
    carries a realm, that realm is read: listed as nothing it is not shown
    and the task fails, shown or not existing it has no such credential.
    """

    # target1 is shared with realm1 and shown to its administrator, target2
    # is not shared with it, target9 does not exist
    TARGETS = ("target1", "target2", "target9")
    CREDS = (
        ("target1/realm2::cred1", KEY),
        ("target2/realm2::cred1", KEY),
        ("target1/cred1", KEY),
    )

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("target", TARGETS)
    def test_credential_of_a_realm_that_is_not_shown_fails(self, target, check_mode):
        """The credential may exist, and it does for two of the targets."""
        blade = _blade(creds=self.CREDS, realm_admin="realm1")
        module = _apply(
            blade,
            name="realm2::cred1",
            target=target,
            state="absent",
            check_mode=check_mode,
        )
        assert _failure(module) == _hidden(target)
        blade.get_realms.assert_called_once_with(names=["realm2"])
        _no_writes(blade)
        assert _stored(blade) == dict(self.CREDS)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("target", TARGETS)
    def test_credential_that_does_not_exist_there_fails_as_well(
        self, target, check_mode
    ):
        """The array gives the same two answers: the module cannot know."""
        blade = _blade(realm_admin="realm1")
        module = _apply(
            blade,
            name="realm2::cred9",
            target=target,
            state="absent",
            check_mode=check_mode,
        )
        assert _failure(module) == _hidden(target, "realm2::cred9")
        _no_writes(blade)

    def test_the_realm_is_read_after_the_credential(self):
        """One more read, and only once the credential is "does not exist"."""
        blade = _blade(creds=self.CREDS, realm_admin="realm1")
        _apply(blade, name="realm2::cred1", state="absent")
        assert [request[0] for request in blade.method_calls] == [
            "get_fleets",
            "get_array_connections",
            "get_targets",
            "get_object_store_remote_credentials",
            "get_realms",
        ]
        blade = _blade(creds=self.CREDS, realm_admin="realm1")
        _apply(blade, name="realm2::cred1", target="target9", state="absent")
        assert [request[0] for request in blade.method_calls] == [
            "get_fleets",
            "get_array_connections",
            "get_targets",
            "get_array_connections",
            "get_targets",
            "get_object_store_remote_credentials",
            "get_realms",
        ]

    @pytest.mark.parametrize("target", TARGETS)
    def test_the_realm_is_the_one_read_that_is_added(self, target):
        """The REST version is not read again for it: a task that names a
        realm sends what the same task without one sends, and the read."""
        blade = _blade(creds=self.CREDS, realm_admin="realm1")
        plain = _apply(blade, name="cred9", target=target, state="absent")
        sent = list(blade.method_calls)
        blade.reset_mock()
        named = _apply(blade, name="realm1::cred9", target=target, state="absent")
        assert named.versions.call_count == plain.versions.call_count
        assert [request[0] for request in blade.method_calls] == [
            request[0] for request in sent
        ] + ["get_realms"]

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("target", TARGETS)
    @pytest.mark.parametrize("realm_admin", [None, "realm1"])
    def test_realm_that_is_shown_has_no_such_credential(
        self, realm_admin, target, check_mode
    ):
        blade = _blade(creds=self.CREDS, realm_admin=realm_admin)
        module = _apply(
            blade,
            name="realm1::cred1",
            target=target,
            state="absent",
            check_mode=check_mode,
        )
        assert _changed(module) is False
        blade.get_realms.assert_called_once_with(names=["realm1"])
        _no_writes(blade)
        assert _stored(blade) == dict(self.CREDS)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("target", TARGETS)
    @pytest.mark.parametrize("realm_admin", [None, "realm1"])
    def test_realm_that_does_not_exist_has_no_credential(
        self, realm_admin, target, check_mode
    ):
        blade = _blade(creds=self.CREDS, realm_admin=realm_admin)
        module = _apply(
            blade,
            name="norealm::cred1",
            target=target,
            state="absent",
            check_mode=check_mode,
        )
        assert _changed(module) is False
        blade.get_realms.assert_called_once_with(names=["norealm"])
        _no_writes(blade)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("target", TARGETS)
    def test_name_without_a_realm_reads_no_realm(self, target, check_mode):
        """A bare name is not resolved to the realm of the identity: the
        array-level credential that is not shown stays "no change"."""
        blade = _blade(creds=self.CREDS, realm_admin="realm1")
        module = _apply(blade, target=target, state="absent", check_mode=check_mode)
        assert _changed(module) is False
        blade.get_realms.assert_not_called()
        _no_writes(blade)
        assert _stored(blade) == dict(self.CREDS)

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_credential_that_is_shown_reads_no_realm(self, check_mode):
        """A task for a credential the array shows sends what it sent before."""
        blade = _blade(creds=[("target1/realm1::cred1", OTHER_KEY)])
        for task in (
            dict(name="realm1::cred1"),
            dict(name="realm1::cred1", force=True),
            dict(name="realm1::cred2"),
            dict(name="realm1::cred1", state="absent"),
        ):
            module = _apply(blade, check_mode=check_mode, **task)
            assert _changed(module) is True
        blade.get_realms.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_state_present_reads_no_realm(self, check_mode):
        """Also where the realm is not shown or does not exist: the array
        answers the create."""
        blade = _blade(realm_admin="realm1")
        for name in ("realm2::cred1", "norealm::cred1"):
            _apply(blade, name=name, check_mode=check_mode)
        blade.get_realms.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("target", TARGETS)
    def test_refused_read_of_the_realm_fails(self, target, check_mode):
        """Only "does not exist" says that there is no realm."""
        blade = _blade()
        blade.get_realms.side_effect = lambda **kw: _error(NOT_PERMITTED, 403)
        module = _apply(
            blade,
            name="realm1::cred1",
            target=target,
            state="absent",
            check_mode=check_mode,
        )
        assert _failure(module) == (
            "Failed to get realm realm1. Error: Operation not permitted."
        )
        _no_writes(blade)

    def test_realm_is_read_as_the_task_names_it(self):
        """Without the blanks around it; the array matches it in any case."""
        blade = _blade(creds=self.CREDS, realm_admin="realm1")
        module = _apply(blade, name=" Realm2 :: cred1 ", state="absent")
        assert _failure(module) == _hidden("target1", "Realm2::cred1", "Realm2")
        blade.get_realms.assert_called_once_with(names=["Realm2"])

    def test_first_part_of_the_name_is_the_realm(self):
        blade = _blade(realm_admin="realm1")
        module = _apply(blade, name="realm2::part::cred1", state="absent")
        assert _failure(module) == _hidden("target1", "realm2::part::cred1")
        blade.get_realms.assert_called_once_with(names=["realm2"])

    def test_answer_without_the_credential_is_checked_as_well(self):
        """Not seen on an array: 200 and no item for a credential asked for
        by name. The module takes that for a credential that does not
        exist, so the realm is read for it too."""
        for realm_admin, failed in (("realm1", True), (None, False)):
            blade = _blade(realm_admin=realm_admin)
            blade.get_object_store_remote_credentials.side_effect = lambda **kw: (
                _valid()
            )
            module = _apply(blade, name="realm2::cred1", state="absent")
            if failed:
                assert _failure(module) == _hidden("target1")
            else:
                assert _changed(module) is False
            blade.get_realms.assert_called_once_with(names=["realm2"])

    @pytest.mark.parametrize("target", TARGETS)
    @pytest.mark.parametrize(
        "api_version,context,read",
        [
            ("2.15", "", None),
            ("2.18", "", None),
            ("2.18", "fb-east", None),
            ("2.19", "", call(names=["realm2"])),
            ("2.23", "", call(names=["realm2"])),
            ("2.19", "fb-east", None),
            ("2.23", "fb-east", None),
            ("2.24", "fb-east", call(names=["realm2"], context_names=["fb-east"])),
            ("2.30", "fb-east", call(names=["realm2"], context_names=["fb-east"])),
            ("2.30", "", call(names=["realm2"])),
        ],
    )
    def test_realm_read_and_rest_version(self, api_version, context, read, target):
        """An array without realms is not asked for one, and the read of a
        realm takes a fleet context from REST 2.24. Where the realm cannot
        be read the task reports no change, as it did before."""
        for check_mode in (True, False):
            blade = _blade(creds=self.CREDS, realm_admin="realm1")
            module = _apply(
                blade,
                name="realm2::cred1",
                target=target,
                state="absent",
                context=context,
                api_version=api_version,
                check_mode=check_mode,
            )
            if read is None:
                assert _changed(module) is False
                blade.get_realms.assert_not_called()
            else:
                assert _failure(module) == _hidden(target)
                assert blade.get_realms.call_args_list == [read]
            _no_writes(blade)
            assert _stored(blade) == dict(self.CREDS)

    def test_fleet_member_reads_the_realm_with_its_own_name(self):
        blade = _blade(creds=self.CREDS)
        blade.get_fleets.side_effect = lambda **kw: _valid([Mock()])
        module = _apply(blade, name="norealm::cred1", state="absent")
        assert _changed(module) is False
        blade.get_realms.assert_called_once_with(
            names=["norealm"], context_names=[LOCAL]
        )

    def test_state_documents_the_realm_that_is_not_shown(self):
        documentation = yaml.safe_load(purefb_remote_cred.DOCUMENTATION)
        state = " ".join(documentation["options"]["state"]["description"])
        assert "in a realm that the identity of the task is not shown" in state
        assert "C(absent) reads that realm before it reports no change" in state
        assert "The task fails when the realm is not shown" in state
        assert "A realm that does not exist has no credential" in state
        assert "For a I(name) without a realm the module cannot tell" in state


class TestRefusedReads:
    """A read the array refuses fails the task with the array's message"""

    REFUSED = (
        "Operation not permitted. "
        "Authorization for 'read' on 'array-connections' is required."
    )

    def test_refused_read_of_the_array_connections(self):
        blade = _blade()
        blade.get_array_connections.side_effect = lambda **kw: _error(self.REFUSED, 403)
        assert _failure(_apply(blade)) == (
            "Failed to get array connections. Error: " + self.REFUSED
        )
        _no_writes(blade)

    def test_refused_read_of_the_array_connections_for_absent(self):
        blade = _blade(creds=[("target1/cred1", KEY)])
        blade.get_array_connections.side_effect = lambda **kw: _error(NOT_PERMITTED)
        module = _apply(blade, state="absent", check_mode=True)
        assert _failure(module) == (
            "Failed to get array connections. Error: Operation not permitted."
        )

    def test_refused_read_of_the_targets(self):
        blade = _blade()
        blade.get_targets.side_effect = lambda **kw: _error(NOT_PERMITTED)
        assert _failure(_apply(blade)) == (
            "Failed to get targets. Error: Operation not permitted."
        )
        _no_writes(blade)

    def test_refused_read_of_the_targets_in_check_mode(self):
        blade = _blade()
        blade.get_targets.side_effect = lambda **kw: _error(NOT_PERMITTED)
        module = _apply(blade, check_mode=True)
        assert "Failed to get targets." in _failure(module)

    def test_refused_read_of_the_credential_is_not_a_create(self):
        blade = _blade(creds=[("target1/cred1", OTHER_KEY)])
        blade.get_object_store_remote_credentials.side_effect = lambda **kw: _error(
            NOT_PERMITTED
        )
        assert _failure(_apply(blade)) == (
            "Failed to get remote credential target1/cred1. "
            "Error: Operation not permitted."
        )
        _no_writes(blade)

    def test_refused_read_of_the_credential_in_check_mode(self):
        blade = _blade()
        blade.get_object_store_remote_credentials.side_effect = lambda **kw: _error(
            NOT_PERMITTED
        )
        module = _apply(blade, name="realm1::cred1", check_mode=True)
        assert "Failed to get remote credential target1/realm1::cred1." in _failure(
            module
        )

    def test_refused_read_of_the_credential_is_not_absent(self):
        blade = _blade(creds=[("target1/cred1", KEY)])
        blade.get_object_store_remote_credentials.side_effect = lambda **kw: _error(
            NOT_PERMITTED
        )
        module = _apply(blade, state="absent")
        assert "Failed to get remote credential target1/cred1." in _failure(module)
        _no_writes(blade)

    def test_fleet_context_the_array_does_not_know(self):
        """It fails in every state and names the array that is not in the fleet."""
        for state in ("absent", "present"):
            for check_mode in (True, False):
                blade = _blade(creds=[("target1/cred1", KEY)])
                blade.get_array_connections.side_effect = lambda **kw: _error(
                    "Cannot find array in fleet"
                )
                module = _apply(
                    blade, state=state, context="fb-west", check_mode=check_mode
                )
                assert _failure(module) == (
                    "Array fb-west named in context is not in the fleet. "
                    "Error: Cannot find array in fleet"
                )
                blade.get_array_connections.assert_called_once_with(
                    context_names=["fb-west"]
                )
                _no_writes(blade)

    def test_fleet_context_the_array_does_not_know_on_a_later_read(self):
        for refused in (
            "get_targets",
            "get_object_store_remote_credentials",
        ):
            blade = _blade(creds=[("target1/cred1", KEY)])
            getattr(blade, refused).side_effect = lambda **kw: _error(
                "Cannot find array in fleet"
            )
            module = _apply(blade, state="absent", context="fb-west")
            assert _failure(module) == (
                "Array fb-west named in context is not in the fleet. "
                "Error: Cannot find array in fleet"
            )
            _no_writes(blade)

    def test_that_answer_without_a_context_keeps_its_message(self):
        blade = _blade(creds=[("target1/cred1", KEY)])
        blade.get_array_connections.side_effect = lambda **kw: _error(
            "Cannot find array in fleet"
        )
        module = _apply(blade, state="absent")
        assert _failure(module) == (
            "Failed to get array connections. Error: Cannot find array in fleet"
        )

    def test_only_does_not_exist_means_absent(self):
        blade = _blade()
        blade.get_object_store_remote_credentials.side_effect = lambda **kw: _error(
            ABSENT
        )
        assert _changed(_apply(blade, state="absent")) is False
        assert _changed(_apply(blade)) is True


def _requests(blade):
    """Every request of a run that takes a fleet context."""
    calls = []
    for method in (
        blade.get_array_connections,
        blade.get_targets,
        blade.get_realms,
        blade.get_object_store_remote_credentials,
        blade.post_object_store_remote_credentials,
        blade.patch_object_store_remote_credentials,
        blade.delete_object_store_remote_credentials,
    ):
        calls.extend(method.call_args_list)
    return calls


class TestContext:
    """The fleet context is sent with every request, from REST 2.17"""

    def test_context_on_every_request(self):
        blade = _blade(creds=[("target1/cred2", OTHER_KEY)])
        _apply(blade, context="fb-east")
        _apply(blade, name="cred2", context="fb-east")
        _apply(blade, name="cred2", state="absent", context="fb-east")
        requests = _requests(blade)
        assert len(requests) == 12
        for request in requests:
            assert request[1]["context_names"] == ["fb-east"]
        blade.get_fleets.assert_not_called()

    def test_fleet_member_uses_its_own_name(self):
        blade = _blade()
        local = Mock()
        local.name = "fb-local"
        blade.get_fleets.side_effect = lambda **kw: _valid([Mock()])
        blade.get_arrays.side_effect = lambda **kw: _valid([local])
        assert _changed(_apply(blade)) is True
        requests = _requests(blade)
        assert len(requests) == 4
        for request in requests:
            assert request[1]["context_names"] == ["fb-local"]

    def test_no_context_outside_a_fleet(self):
        blade = _blade()
        assert _changed(_apply(blade)) is True
        for request in _requests(blade):
            assert "context_names" not in request[1]
        blade.get_arrays.assert_not_called()

    @pytest.mark.parametrize("context", ["fb-east", LOCAL])
    def test_no_context_before_rest_2_17(self, context):
        # the context is ignored: the task is carried out on the array itself
        blade = _blade(creds=[("target1/cred2", OTHER_KEY)])
        _apply(blade, context=context, api_version="2.16")
        _apply(blade, name="cred2", context=context, api_version="2.16")
        _apply(blade, name="cred2", state="absent", context=context, api_version="2.16")
        requests = _requests(blade)
        assert len(requests) == 12
        for request in requests:
            assert "context_names" not in request[1]
        blade.get_fleets.assert_not_called()


class TestContextOnAnArrayWithoutFleets:
    """Below REST 2.17 an array has no fleets and no request carries a context.

    Every request of the task is carried out on the array that receives it.
    A context is ignored there, whatever array it names, for every state and
    in check mode: the task sends what it sends without a context, and the
    name of the array is not read.
    """

    CREDS = (("target1/cred2", OTHER_KEY),)
    # (the task, the write it sends)
    TASKS = [
        (dict(), "post_object_store_remote_credentials"),
        (dict(name="cred2"), "patch_object_store_remote_credentials"),
        (dict(name="cred2", access_key=OTHER_KEY), None),
        (
            dict(name="cred2", access_key=OTHER_KEY, force=True),
            "patch_object_store_remote_credentials",
        ),
        (dict(name="cred2", state="absent"), "delete_object_store_remote_credentials"),
        (dict(name="cred9", state="absent"), None),
        (dict(target="target9", state="absent"), None),
    ]
    WRITES = (
        "post_object_store_remote_credentials",
        "patch_object_store_remote_credentials",
        "delete_object_store_remote_credentials",
    )

    def _run(self, task, context, api_version="2.16", check_mode=False):
        blade = _blade(creds=self.CREDS)
        module = _apply(
            blade,
            check_mode=check_mode,
            api_version=api_version,
            context=context,
            **task
        )
        return module, blade

    def _written(self, blade):
        return [
            request[0] for request in blade.method_calls if request[0] in self.WRITES
        ]

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("api_version", ["2.15", "2.16"])
    @pytest.mark.parametrize(
        "context",
        ["fb-east", "fb-local,fb-east", "fleet1", "fb-local", " FB-LOCAL "],
    )
    @pytest.mark.parametrize("task,write", TASKS)
    def test_context_is_ignored(self, task, write, context, api_version, check_mode):
        """What the same task sends without a context."""
        module, blade = self._run(task, context, api_version, check_mode)
        plain, twin = self._run(task, "", api_version, check_mode)
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args == plain.exit_json.call_args
        assert self._written(blade) == ([write] if write and not check_mode else [])
        assert blade.mock_calls == twin.mock_calls
        assert blade.get_arrays.call_count == 0
        assert _stored(blade) == _stored(twin)
        for request in _requests(blade):
            assert "context_names" not in request[1]

    @pytest.mark.parametrize("api_version", ["2.15", "2.16", "2.17", "2.30"])
    @pytest.mark.parametrize("task,write", TASKS)
    def test_task_without_a_context_does_not_read_the_name_of_the_array(
        self, task, write, api_version
    ):
        module, blade = self._run(task, "", api_version)
        module.fail_json.assert_not_called()
        assert blade.get_arrays.call_count == 0
        assert self._written(blade) == ([write] if write else [])
        for request in _requests(blade):
            assert "context_names" not in request[1]

    @pytest.mark.parametrize("api_version", ["2.17", "2.24", "2.30"])
    @pytest.mark.parametrize("task,write", TASKS)
    def test_array_with_fleets_is_left_to_answer_for_the_context(
        self, task, write, api_version
    ):
        """Unchanged: from REST 2.17 every request carries the context and
        the name of the array is not read for it."""
        module, blade = self._run(task, "fb-east", api_version)
        module.fail_json.assert_not_called()
        assert blade.get_arrays.call_count == 0
        assert self._written(blade) == ([write] if write else [])
        assert len(_requests(blade)) >= 3
        for request in _requests(blade):
            assert request[1]["context_names"] == ["fb-east"]

    @pytest.mark.parametrize("state", ["present", "absent"])
    def test_name_that_is_no_credential_is_settled_before_the_context(self, state):
        """Unchanged: what the names of the task alone decide comes before
        the array is contacted."""
        blade = _blade(creds=self.CREDS)
        module = _apply(
            blade, api_version="2.16", state=state, name="cred*", context="fb-east"
        )
        module.login.assert_not_called()
        assert blade.mock_calls == []


class TestModule:
    """Module plumbing and documentation"""

    def test_missing_sdk(self):
        module = _module()
        blade = _blade()
        _run(module, blade, has_sdk=False)
        assert _failure(module) == "py-pure-client sdk is required for this module"
        blade.get_array_connections.assert_not_called()

    def test_argument_spec(self):
        module = _module()
        ansible_module = _run(module, _blade())
        spec = ansible_module.call_args[0][0]
        assert spec["name"] == {"type": "str", "required": True}
        assert spec["target"] == {"type": "str", "required": True}
        assert spec["secret"]["no_log"] is True
        assert spec["state"]["choices"] == ["present", "absent"]
        assert ansible_module.call_args[1] == {
            "required_if": [["state", "present", ["access_key", "secret"]]],
            "supports_check_mode": True,
        }

    def test_examples_use_documented_options_only(self):
        documented = set(yaml.safe_load(purefb_remote_cred.DOCUMENTATION)["options"])
        documented.update(["fb_url", "api_token"])
        examples = yaml.safe_load(purefb_remote_cred.EXAMPLES)
        tasks = [
            task["everpure.flashblade.purefb_remote_cred"]
            for task in examples
            if "everpure.flashblade.purefb_remote_cred" in task
        ]
        assert len(tasks) >= 2
        for task in tasks:
            assert set(task) <= documented

    def test_examples_have_a_realm_credential(self):
        examples = yaml.safe_load(purefb_remote_cred.EXAMPLES)
        tasks = [
            task["everpure.flashblade.purefb_remote_cred"]
            for task in examples
            if "::" in task["everpure.flashblade.purefb_remote_cred"]["name"]
        ]
        assert tasks
        for task in tasks:
            assert "::" not in task["target"]

    def test_name_documents_the_realm_form(self):
        options = yaml.safe_load(purefb_remote_cred.DOCUMENTATION)["options"]
        assert "C(realm::name)" in " ".join(options["name"]["description"])

    def test_target_documents_what_it_names(self):
        options = yaml.safe_load(purefb_remote_cred.DOCUMENTATION)["options"]
        description = " ".join(options["target"]["description"])
        assert "initialize the S3 bucket" not in description
        assert "remote array" in description
        assert "S3 target" in description
        assert "never carries a realm prefix" in description
        assert "purefb_resource_access" in description

    def test_description_has_the_realm_administrator_rule(self):
        description = " ".join(
            yaml.safe_load(purefb_remote_cred.DOCUMENTATION)["description"]
        )
        assert "C(realm::name)" in description
        assert "A realm-scoped administrator must use the realm-qualified name" in (
            description
        )
