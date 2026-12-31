# Copyright: (c) 2026, Everpure Ansible Team <pure-ansible-team@everpuredata.com>
# GNU General Public License v3.0+ (see COPYING.GPLv3 or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Unit tests for purefb_s3user module."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import sys
import importlib
import multiprocessing
import ctypes
from unittest.mock import Mock, call, patch, MagicMock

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

from plugins.module_utils.version import LooseVersion as RealLooseVersion
from plugins.modules import purefb_s3user
from plugins.modules.purefb_s3user import main

MOD = "plugins.modules.purefb_s3user"

# Synthetic access key IDs; the array names a key of a user in a realm
# realm::<access key ID> and reports the bare ID as access_key_id.
KEY_A = "PSFBIAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
KEY_B = "PSFBIBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB"
KEY_NONE = "PSFBINONENONENONENONENONENONENONENONENONE"
SECRET = "synthetic-secret-for-unit-tests"

NO_ACCOUNT = "Object store account does not exist."
NO_USER = "Object store user does not exist."
NO_KEY = "Access key does not exist."
NO_POLICY = "Policy does not exist."
NO_MEMBER = "Member does not exist."
NO_REALM = "Realm does not exist."
USER_EXISTS = "User already exists."
KEY_REALM = "User and imported access key must belong to the same realm."
KEY_TAKEN = "The access key provided already belongs to a user."
POLICY_ACCOUNT = "Cannot add policy to user in a different account."
REFUSED = "Operation not permitted."
NO_NAME = "Missing or invalid parameter."
MANY_NAMES = "Cannot process more than one name at a time."
MANY_KEYS_PATCH = "Cannot update more than one access keys at a time."
MANY_KEYS_DELETE = "Cannot delete more than one access keys at a time."
# What the array says to a request whose context names no array of the fleet.
NOT_IN_FLEET = "Cannot find array in fleet"
# The reasons the name check of the collection gives in its warning.
LIST_OR_PATTERN = "the array reads a comma as a separator of names and * as a pattern"
EMPTY = "it is empty"
CONTROL_CHARACTER = "it holds a control character"


@pytest.fixture(autouse=True)
def fleet_message_of_the_collection():
    """Give the module the function that words a context outside the fleet.

    The module imports it from module_utils, which this file replaces with a
    stand-in. The function itself needs no client.
    """
    common = importlib.import_module("plugins.module_utils.common")
    with patch(MOD + ".context_not_in_fleet", common.context_not_in_fleet):
        yield


def _params(**overrides):
    params = {
        "name": "user1",
        "account": "acc1",
        "access_key": False,
        "multiple_keys": False,
        "imported_key": None,
        "key_name": None,
        "enable_key": True,
        "imported_secret": None,
        "policy": None,
        "state": "present",
        "context": "",
    }
    params.update(overrides)
    return params


def _module(check_mode=False, **overrides):
    module = Mock()
    module.params = _params(**overrides)
    module.check_mode = check_mode
    module.exit_json = Mock(side_effect=SystemExit)
    module.fail_json = Mock(side_effect=SystemExit)
    return module


def _ok(items=None):
    """A 200 answer. Only a successful answer has items."""
    res = Mock(spec=["status_code", "items"])
    res.status_code = 200
    res.items = list(items or [])
    return res


def _error(message, status_code=400):
    """An error answer as the SDK returns it: errors, and no items at all."""
    res = Mock(spec=["status_code", "errors"])
    res.status_code = status_code
    error = Mock()
    error.message = message
    res.errors = [error]
    return res


def _error_message(res, default="Unknown error"):
    """What module_utils.common.get_error_message returns for an answer."""
    errors = getattr(res, "errors", None)
    return errors[0].message if errors else default


def _realm(name):
    return name.rpartition("::")[0]


def _named(name):
    item = Mock()
    item.name = name
    return item


def _account(name):
    """An object store account as GET /object-store-accounts returns it."""
    account = _named(name)
    account.id = "id-of-" + name.lower()
    return account


def _user(name):
    """An object store user as GET and POST /object-store-users return it."""
    user = _named(name)
    user.id = "id-of-" + name.lower()
    return user


def _member(user, policy):
    """A policy membership as the array returns it: a member and a policy."""
    item = Mock(spec=["member", "policy"])
    item.member = _named(user)
    item.policy = _named(policy)
    item.policy.id = "id-of-" + policy.lower()
    return item


def _policy(name, owner=True):
    """An access policy as GET /object-store-access-policies returns it.

    A policy of an account refers to that account by id and name. A policy
    the array ships belongs to no account: its reference holds no field.
    """
    policy = _named(name)
    policy.id = "id-of-" + name.lower()
    if owner and not name.lower().startswith("pure:policy/"):
        policy.account = _account(name.rpartition("/")[0])
    else:
        policy.account = Mock(spec=[])
    return policy


def _key(name, user, enabled=True, secret=None):
    """An access key as GET /object-store-access-keys returns it."""
    key = Mock()
    key.name = name
    key.access_key_id = name.rpartition("::")[2]
    key.enabled = enabled
    key.secret_access_key = secret
    key.user = _named(user)
    return key


class _Array:
    """A small stateful stand-in for the array.

    Accounts, users and access keys are held by name; names are matched
    without regard to case and returned as stored, as the array does. A
    read by name of something that is not there answers 400 with the
    array's "does not exist" text. A generated access key of a user in a
    realm is named realm::<ID>; an import is refused when the name is not
    in the realm of the user or the name is taken. A comma separates
    names: a read of users or access keys answers every object on the
    list, and a request that would create a second user, or change or
    delete a second access key, is refused. An access policy is named
    account/policy and belongs to that account; a read of a comma list
    answers every policy on it. A policy is attached only to a user of
    its own account, a policy the array ships to any user. A user is
    created once and deleted by name or by id. A realm in realms is shown
    to the identity of the task; a realm in hidden exists but is not shown
    and is read as a 200 answer without an item; any other realm does not
    exist. refuse maps a blade method to a message: that call then answers
    400 with it.
    """

    def __init__(
        self,
        accounts=("acc1",),
        users=(),
        keys=(),
        policies=(),
        policy_owner=True,
        realms=("realm1",),
        hidden=(),
    ):
        self.accounts = list(accounts)
        self.users = list(users)
        self.keys = dict((key.name, key) for key in keys)
        self.policies = list(policies)
        self.policy_owner = policy_owner
        self.realms = list(realms)
        self.hidden = list(hidden)
        self.attached = set()
        self.refuse = {}
        self.generated = 0
        blade = Mock()
        blade.get_fleets.side_effect = self._wrap("get_fleets", self._fleets)
        for method in (
            "get_realms",
            "get_object_store_accounts",
            "get_object_store_users",
            "post_object_store_users",
            "delete_object_store_users",
            "get_object_store_access_keys",
            "post_object_store_access_keys",
            "patch_object_store_access_keys",
            "delete_object_store_access_keys",
            "get_object_store_access_policies",
            "get_object_store_users_object_store_access_policies",
            "post_object_store_access_policies_object_store_users",
            "delete_object_store_access_policies_object_store_users",
        ):
            getattr(blade, method).side_effect = self._wrap(
                method, getattr(self, "_" + method)
            )
        self.blade = blade

    def _wrap(self, method, handler):
        def call(**kwargs):
            if method in self.refuse:
                return _error(self.refuse[method])
            return handler(**kwargs)

        return call

    @staticmethod
    def _find(names, wanted):
        for name in names:
            if name.lower() == wanted.lower():
                return name
        return None

    @staticmethod
    def _split(names):
        """The names of a request: the array reads a comma as a separator."""
        return [part for name in names for part in name.split(",")]

    def _fleets(self, **kwargs):
        return _ok([])

    def _get_object_store_accounts(self, **kwargs):
        if "" in kwargs["names"]:
            return _error(NO_NAME)
        found = self._find(self.accounts, kwargs["names"][0])
        return _ok([_account(found)]) if found else _error(NO_ACCOUNT)

    def _get_realms(self, **kwargs):
        name = kwargs["names"][0]
        found = self._find(self.realms, name)
        if found:
            return _ok([_named(found)])
        if self._find(self.hidden, name):
            return _ok([])
        return _error(NO_REALM)

    def _get_object_store_users(self, **kwargs):
        found = [self._find(self.users, name) for name in self._split(kwargs["names"])]
        if None in found:
            return _error(NO_USER)
        return _ok([_user(name) for name in self.users if name in found])

    def _post_object_store_users(self, **kwargs):
        if len(self._split(kwargs["names"])) > 1:
            return _error(MANY_NAMES)
        if self._find(self.users, kwargs["names"][0]):
            return _error(USER_EXISTS)
        self.users.append(kwargs["names"][0])
        return _ok([_user(kwargs["names"][0])])

    def _delete_object_store_users(self, **kwargs):
        if "ids" in kwargs:
            by_id = dict((_user(name).id, name) for name in self.users)
            found = by_id.get(kwargs["ids"][0])
        else:
            found = self._find(self.users, kwargs["names"][0])
        if not found:
            return _error(NO_USER)
        self.users.remove(found)
        for name in [n for n, k in self.keys.items() if k.user.name == found]:
            del self.keys[name]
        self.attached = set(pair for pair in self.attached if pair[0] != found)
        return _ok()

    def _get_object_store_access_keys(self, **kwargs):
        names = kwargs.get("names")
        if names is None:
            return _ok(self.keys.values())
        if "" in names:
            return _error(NO_NAME)
        found = [self._find(self.keys, name) for name in self._split(names)]
        if None in found:
            return _error(NO_KEY)
        return _ok([key for name, key in self.keys.items() if name in found])

    def _post_object_store_access_keys(self, **kwargs):
        body = kwargs["object_store_access_key"]
        user = self._find(self.users, body["user"]["name"])
        if not user:
            return _error(NO_USER)
        names = kwargs.get("names")
        if names:
            name = names[0]
            if _realm(name).lower() != _realm(user).lower():
                return _error(KEY_REALM)
            if self._find(self.keys, name):
                return _error(KEY_TAKEN)
            secret = None
        else:
            self.generated += 1
            name = "PSFBIGENERATED{0:04d}".format(self.generated)
            if _realm(user):
                name = "{0}::{1}".format(_realm(user), name)
            secret = SECRET
        self.keys[name] = _key(name, user, secret=secret)
        return _ok([self.keys[name]])

    def _patch_object_store_access_keys(self, **kwargs):
        if len(self._split(kwargs["names"])) > 1:
            return _error(MANY_KEYS_PATCH)
        found = self._find(self.keys, kwargs["names"][0])
        if not found:
            return _error(NO_KEY)
        self.keys[found].enabled = kwargs["object_store_access_key"]["enabled"]
        return _ok([self.keys[found]])

    def _delete_object_store_access_keys(self, **kwargs):
        if len(self._split(kwargs["names"])) > 1:
            return _error(MANY_KEYS_DELETE)
        found = self._find(self.keys, kwargs["names"][0])
        if not found:
            return _error(NO_KEY)
        del self.keys[found]
        return _ok()

    def _get_object_store_access_policies(self, **kwargs):
        found = [
            self._find(self.policies, name) for name in self._split(kwargs["names"])
        ]
        if None in found:
            return _error(NO_POLICY)
        return _ok(
            [
                _policy(name, self.policy_owner)
                for name in self.policies
                if name in found
            ]
        )

    def _attachment(self, kwargs):
        """The attachment a request names, as it is held, or None."""
        wanted = (kwargs["member_names"][0].lower(), kwargs["policy_names"][0].lower())
        for pair in self.attached:
            if (pair[0].lower(), pair[1].lower()) == wanted:
                return pair
        return None

    def _get_object_store_users_object_store_access_policies(self, **kwargs):
        user = self._find(self.users, kwargs["member_names"][0])
        if not user:
            return _error(NO_MEMBER)
        if "policy_names" in kwargs:
            pair = self._attachment(kwargs)
            return _ok([_member(*pair)] if pair else [])
        return _ok(
            [
                _member(*pair)
                for pair in sorted(self.attached)
                if pair[0].lower() == user.lower()
            ]
        )

    def _post_object_store_access_policies_object_store_users(self, **kwargs):
        user = kwargs["member_names"][0]
        policy = self._find(self.policies, kwargs["policy_names"][0])
        if not policy:
            return _error(NO_POLICY)
        if not policy.lower().startswith("pure:policy/"):
            if policy.rpartition("/")[0].lower() != user.rpartition("/")[0].lower():
                return _error(POLICY_ACCOUNT)
        self.attached.add((user, policy))
        return _ok()

    def _delete_object_store_access_policies_object_store_users(self, **kwargs):
        self.attached.discard(self._attachment(kwargs))
        return _ok()

    def enabled(self, name):
        return self.keys[name].enabled

    def keys_of(self, user):
        return sorted(n for n, k in self.keys.items() if k.user.name == user)


def _run(module, array, api_version="2.30"):
    """Run main() against the stand-in array; return the AnsibleModule mock."""
    with patch(MOD + ".AnsibleModule", return_value=module) as ansible_module, patch(
        MOD + ".get_system", return_value=array.blade
    ), patch(MOD + ".get_rest_api_version", return_value=api_version), patch(
        MOD + ".LooseVersion", RealLooseVersion
    ), patch(
        MOD + ".HAS_PYPURECLIENT", True
    ), patch(
        MOD + ".ObjectStoreAccessKey", side_effect=lambda **kw: kw
    ), patch(
        MOD + ".ObjectStoreAccessKeyPost", side_effect=lambda **kw: kw
    ), patch(
        MOD + ".get_error_message", side_effect=_error_message
    ):
        try:
            main()
        except SystemExit:
            pass
    return ansible_module


def _changed(module):
    module.fail_json.assert_not_called()
    module.exit_json.assert_called_once()
    return module.exit_json.call_args[1]["changed"]


def _facts(module):
    return module.exit_json.call_args[1]["s3user_info"]


def _failure(module):
    """The message of the one and only fail_json; nothing may exit after it."""
    module.fail_json.assert_called_once()
    module.exit_json.assert_not_called()
    return module.fail_json.call_args[1]["msg"]


def _warnings(module):
    return [call[0][0] for call in module.warn.call_args_list]


def _no_writes(blade):
    blade.post_object_store_users.assert_not_called()
    blade.delete_object_store_users.assert_not_called()
    blade.post_object_store_access_keys.assert_not_called()
    blade.patch_object_store_access_keys.assert_not_called()
    blade.delete_object_store_access_keys.assert_not_called()
    blade.post_object_store_access_policies_object_store_users.assert_not_called()
    blade.delete_object_store_access_policies_object_store_users.assert_not_called()


def _twins():
    """The same access key ID outside any realm and in realm realm1."""
    return _Array(
        accounts=["acc1", "realm1::acc1"],
        users=["acc1/user1", "realm1::acc1/user1"],
        keys=[
            _key(KEY_A, "acc1/user1"),
            _key("realm1::" + KEY_A, "realm1::acc1/user1"),
        ],
    )


class TestUsers:
    """Create, update and delete of users and their access keys."""

    def test_missing_sdk_fails(self):
        module = _module()
        with patch(MOD + ".AnsibleModule", return_value=module), patch(
            MOD + ".HAS_PYPURECLIENT", False
        ):
            try:
                main()
            except SystemExit:
                pass
        assert "py-pure-client" in _failure(module)

    def test_missing_account_fails(self):
        array = _Array(accounts=[])
        module = _module()
        _run(module, array)
        assert _failure(module) == "Object Store Account acc1 does not exist"
        _no_writes(array.blade)

    def test_account_name_is_lowercased_with_a_warning(self):
        array = _Array(users=["acc1/user1"])
        module = _module(account="ACC1")
        _run(module, array)
        assert _changed(module) is False
        assert module.params["account"] == "acc1"
        assert _warnings(module) == ["Changing account name to lowercase..."]

    def test_create_user(self):
        array = _Array()
        module = _module()
        _run(module, array)
        assert _changed(module) is True
        assert _facts(module) == {}
        assert array.users == ["acc1/user1"]
        array.blade.post_object_store_users.assert_called_once_with(
            names=["acc1/user1"]
        )
        array.blade.post_object_store_access_keys.assert_not_called()

    def test_create_user_is_idempotent(self):
        array = _Array(users=["acc1/user1"])
        module = _module()
        _run(module, array)
        assert _changed(module) is False
        _no_writes(array.blade)

    def test_create_user_check_mode_sends_nothing(self):
        array = _Array()
        module = _module(check_mode=True, access_key=True)
        _run(module, array)
        assert _changed(module) is True
        assert _facts(module) == {}
        _no_writes(array.blade)

    def test_create_user_in_a_realm_account(self):
        array = _Array(accounts=["realm1::acc1"])
        module = _module(account="realm1::acc1")
        _run(module, array)
        assert _changed(module) is True
        assert array.users == ["realm1::acc1/user1"]

    def test_create_user_failure_reports_the_array_message(self):
        array = _Array()
        array.refuse["post_object_store_users"] = REFUSED
        module = _module()
        _run(module, array)
        assert REFUSED in _failure(module)

    def test_create_with_access_key_returns_the_key(self):
        array = _Array()
        module = _module(access_key=True)
        _run(module, array)
        assert _changed(module) is True
        facts = _facts(module)["fb_s3user"]
        assert facts["user"] == "acc1/user1"
        assert facts["enabled"] is True
        assert facts["access_key"] == SECRET
        assert facts["access_id"] == "PSFBIGENERATED0001"
        assert array.keys_of("acc1/user1") == ["PSFBIGENERATED0001"]
        array.blade.patch_object_store_access_keys.assert_not_called()

    def test_create_with_disabled_access_key(self):
        array = _Array()
        module = _module(access_key=True, enable_key=False)
        _run(module, array)
        assert _changed(module) is True
        assert _facts(module)["fb_s3user"]["enabled"] is False
        assert array.enabled("PSFBIGENERATED0001") is False

    def test_access_key_overrides_imported_key_with_a_warning(self):
        array = _Array()
        module = _module(access_key=True, imported_key=KEY_A, imported_secret=SECRET)
        _run(module, array)
        assert _changed(module) is True
        assert "'access_key: true' overrides imported keys" in _warnings(module)
        assert array.keys_of("acc1/user1") == ["PSFBIGENERATED0001"]

    def test_create_rolls_back_when_the_access_key_fails(self):
        array = _Array()
        array.refuse["post_object_store_access_keys"] = REFUSED
        module = _module(access_key=True)
        _run(module, array)
        assert REFUSED in _failure(module)
        assert array.users == []
        array.blade.delete_object_store_users.assert_called_once_with(
            names=["acc1/user1"]
        )

    def test_create_with_imported_key(self):
        array = _Array()
        module = _module(imported_key=KEY_A, imported_secret=SECRET)
        _run(module, array)
        assert _changed(module) is True
        assert _facts(module) == {}
        array.blade.post_object_store_access_keys.assert_called_once_with(
            names=[KEY_A],
            object_store_access_key={
                "user": {"name": "acc1/user1"},
                "secret_access_key": SECRET,
            },
        )
        assert array.keys_of("acc1/user1") == [KEY_A]

    def test_create_with_imported_key_disabled(self):
        array = _Array()
        module = _module(imported_key=KEY_A, imported_secret=SECRET, enable_key=False)
        _run(module, array)
        assert _changed(module) is True
        assert array.enabled(KEY_A) is False

    def test_create_rolls_back_when_the_import_is_refused(self):
        array = _Array()
        array.refuse["post_object_store_access_keys"] = (
            "The access key/secret key combination provided is invalid or "
            "unable to be imported"
        )
        module = _module(imported_key=KEY_A, imported_secret="wrong")
        _run(module, array)
        assert "unable to be imported" in _failure(module)
        assert array.users == []

    def test_create_with_policies(self):
        array = _Array(policies=["pure:policy/object-read", "acc1/pol1"])
        module = _module(policy=["pure:policy/object-read", "acc1/pol1"])
        _run(module, array)
        assert _changed(module) is True
        assert array.attached == set(
            [("acc1/user1", "pure:policy/object-read"), ("acc1/user1", "acc1/pol1")]
        )
        assert _warnings(module) == []

    def test_create_in_a_realm_with_the_realm_form_of_a_policy(self):
        array = _Array(accounts=["realm1::acc1"], policies=["realm1::acc1/pol1"])
        module = _module(account="realm1::acc1", policy=["realm1::acc1/pol1"])
        _run(module, array)
        assert _changed(module) is True
        assert array.attached == set([("realm1::acc1/user1", "realm1::acc1/pol1")])

    def test_create_with_a_shipped_policy_in_a_realm(self):
        array = _Array(accounts=["realm1::acc1"], policies=["pure:policy/object-read"])
        module = _module(account="realm1::acc1", policy=["pure:policy/object-read"])
        _run(module, array)
        assert _changed(module) is True
        assert array.attached == set(
            [("realm1::acc1/user1", "pure:policy/object-read")]
        )

    def test_default_full_access_is_dropped_for_an_explicit_list(self):
        array = _Array(policies=["pure:policy/object-read"])
        post_user = array.blade.post_object_store_users.side_effect

        def post_with_default(**kwargs):
            array.attached.add((kwargs["names"][0], "pure:policy/full-access"))
            return post_user(**kwargs)

        array.blade.post_object_store_users.side_effect = post_with_default
        module = _module(policy=["pure:policy/object-read"])
        _run(module, array)
        assert _changed(module) is True
        assert array.attached == set([("acc1/user1", "pure:policy/object-read")])

    def test_existing_user_with_one_key_gets_no_second_key(self):
        array = _Array(users=["acc1/user1"], keys=[_key(KEY_A, "acc1/user1")])
        module = _module(access_key=True)
        _run(module, array)
        assert _changed(module) is False
        assert _facts(module) == {}
        _no_writes(array.blade)

    def test_existing_user_without_key_gets_one(self):
        array = _Array(users=["acc1/user1", "acc1/user2"])
        array.keys[KEY_B] = _key(KEY_B, "acc1/user2")
        module = _module(access_key=True)
        _run(module, array)
        assert _changed(module) is True
        assert _facts(module)["fb_s3user"]["access_id"] == "PSFBIGENERATED0001"
        assert array.keys_of("acc1/user1") == ["PSFBIGENERATED0001"]

    def test_second_key_with_multiple_keys(self):
        array = _Array(users=["acc1/user1"], keys=[_key(KEY_A, "acc1/user1")])
        module = _module(access_key=True, multiple_keys=True)
        _run(module, array)
        assert _changed(module) is True
        assert len(array.keys_of("acc1/user1")) == 2

    def test_second_key_check_mode(self):
        array = _Array(users=["acc1/user1"], keys=[_key(KEY_A, "acc1/user1")])
        module = _module(check_mode=True, access_key=True, multiple_keys=True)
        _run(module, array)
        assert _changed(module) is True
        _no_writes(array.blade)

    def test_third_key_is_refused_with_a_warning(self):
        array = _Array(
            users=["acc1/user1"],
            keys=[_key(KEY_A, "acc1/user1"), _key(KEY_B, "acc1/user1")],
        )
        module = _module(access_key=True, multiple_keys=True)
        _run(module, array)
        assert _changed(module) is False
        assert _warnings(module) == [
            "Object Store User acc1/user1: Maximum Access Key count reached"
        ]
        _no_writes(array.blade)

    def test_generated_key_failure_on_an_existing_user(self):
        array = _Array(users=["acc1/user1"])
        array.refuse["post_object_store_access_keys"] = REFUSED
        module = _module(access_key=True)
        _run(module, array)
        assert REFUSED in _failure(module)
        assert array.users == ["acc1/user1"]

    def test_import_for_an_existing_user(self):
        array = _Array(users=["acc1/user1"])
        module = _module(imported_key=KEY_A, imported_secret=SECRET)
        _run(module, array)
        assert _changed(module) is True
        assert array.keys_of("acc1/user1") == [KEY_A]

    def test_import_for_an_existing_user_disabled(self):
        array = _Array(users=["acc1/user1"])
        module = _module(imported_key=KEY_A, imported_secret=SECRET, enable_key=False)
        _run(module, array)
        assert _changed(module) is True
        assert array.enabled(KEY_A) is False

    def test_import_is_idempotent(self):
        array = _Array(users=["acc1/user1"], keys=[_key(KEY_A, "acc1/user1")])
        module = _module(imported_key=KEY_A, imported_secret=SECRET)
        _run(module, array)
        assert _changed(module) is False
        assert _warnings(module) == []
        _no_writes(array.blade)

    def test_import_of_another_users_key_warns_for_an_existing_user(self):
        array = _Array(
            users=["acc1/user1", "acc1/user2"], keys=[_key(KEY_A, "acc1/user2")]
        )
        module = _module(imported_key=KEY_A, imported_secret=SECRET)
        _run(module, array)
        assert _changed(module) is False
        assert _warnings(module) == [
            "Imported key provided already belongs to another user"
        ]
        _no_writes(array.blade)

    def test_import_failure_on_an_existing_user(self):
        array = _Array(users=["acc1/user1"])
        array.refuse["post_object_store_access_keys"] = REFUSED
        module = _module(imported_key=KEY_A, imported_secret=SECRET)
        _run(module, array)
        assert REFUSED in _failure(module)

    def test_delete_user(self):
        array = _Array(users=["acc1/user1"], keys=[_key(KEY_A, "acc1/user1")])
        module = _module(state="absent")
        _run(module, array)
        assert _changed(module) is True
        assert array.users == []
        array.blade.delete_object_store_users.assert_called_once_with(
            names=["acc1/user1"]
        )

    def test_delete_user_check_mode(self):
        array = _Array(users=["acc1/user1"])
        module = _module(check_mode=True, state="absent")
        _run(module, array)
        assert _changed(module) is True
        _no_writes(array.blade)

    def test_delete_missing_user_is_unchanged(self):
        array = _Array()
        module = _module(state="absent")
        _run(module, array)
        assert _changed(module) is False
        _no_writes(array.blade)

    def test_delete_user_failure(self):
        array = _Array(users=["acc1/user1"])
        array.refuse["delete_object_store_users"] = REFUSED
        module = _module(state="absent")
        _run(module, array)
        assert "Deletion failed" in _failure(module)

    def test_delete_user_failure_reports_the_array_message(self):
        for account in ("acc1", "realm1::acc1"):
            array = _Array(accounts=[account], users=[account + "/user1"])
            array.refuse["delete_object_store_users"] = REFUSED
            module = _module(state="absent", account=account)
            _run(module, array)
            assert _failure(module) == (
                "Object Store Account user1: Deletion failed. Error: " + REFUSED
            )
            assert array.users == [account + "/user1"]

    def test_delete_user_failure_without_a_message_from_the_array(self):
        array = _Array(users=["acc1/user1"])
        refused = Mock(spec=["status_code", "errors"])
        refused.status_code = 500
        refused.errors = []
        array.blade.delete_object_store_users.side_effect = lambda **kwargs: refused
        module = _module(state="absent")
        _run(module, array)
        assert _failure(module) == (
            "Object Store Account user1: Deletion failed. Error: Unknown error"
        )

    def test_delete_user_failure_in_a_fleet_context(self):
        array = _Array(users=["acc1/user1"])
        array.refuse["delete_object_store_users"] = REFUSED
        module = _module(state="absent", context="fb2")
        _run(module, array)
        assert _failure(module).endswith("Deletion failed. Error: " + REFUSED)
        array.blade.delete_object_store_users.assert_called_once_with(
            names=["acc1/user1"], context_names=["fb2"]
        )

    def test_delete_user_check_mode_never_reaches_the_refusal(self):
        array = _Array(users=["acc1/user1"])
        array.refuse["delete_object_store_users"] = REFUSED
        module = _module(check_mode=True, state="absent")
        _run(module, array)
        assert _changed(module) is True
        _no_writes(array.blade)

    def test_failed_removal_of_a_new_user_reports_both_refusals(self):
        """The removal of a new user whose access key the array refused"""
        for account in ("acc1", "realm1::acc1"):
            array = _Array(accounts=[account])
            array.refuse["post_object_store_access_keys"] = REFUSED
            array.refuse["delete_object_store_users"] = "User is in use."
            module = _module(account=account, access_key=True)
            _run(module, array)
            assert _failure(module) == (
                "Object Store User {0}/user1 creation failed. Error: Operation not "
                "permitted. Object store user {0}/user1 was created by this task "
                "and could not be removed again, so it is left on the array "
                "without an access key. Error of the removal: User is in "
                "use.".format(account)
            )
            assert array.users == [account + "/user1"]
            assert array.keys == {}

    def test_failed_removal_of_a_new_user_after_a_refused_import(self):
        array = _Array()
        # the array ends this message without a period
        array.refuse["post_object_store_access_keys"] = (
            "The access key/secret key combination provided is invalid or "
            "unable to be imported"
        )
        array.refuse["delete_object_store_users"] = "User is in use."
        module = _module(imported_key=KEY_A, imported_secret=SECRET)
        _run(module, array)
        assert _failure(module) == (
            "Object Store User acc1/user1 creation failed with imported access "
            "key. Error: The access key/secret key combination provided is "
            "invalid or unable to be imported. Object store user acc1/user1 was "
            "created by this task and could not be removed again, so it is left "
            "on the array without an access key. Error of the removal: User is "
            "in use."
        )
        assert SECRET not in str(module.fail_json.call_args)
        assert array.users == ["acc1/user1"]

    def test_failed_removal_of_a_new_user_in_a_fleet_context(self):
        array = _Array()
        array.refuse["post_object_store_access_keys"] = REFUSED
        array.refuse["delete_object_store_users"] = "User is in use."
        module = _module(access_key=True, context="fb2")
        _run(module, array)
        assert _failure(module).endswith(
            "is left on the array without an access key. Error of the removal: "
            "User is in use."
        )
        array.blade.delete_object_store_users.assert_called_once_with(
            names=["acc1/user1"], context_names=["fb2"]
        )

    def test_refused_access_key_of_a_new_user_keeps_its_message(self):
        """The user is removed and the task fails with the refusal of the key"""
        array = _Array(users=["acc1/user2"], keys=[_key(KEY_B, "acc1/user2")])
        array.refuse["post_object_store_access_keys"] = REFUSED
        module = _module(access_key=True, enable_key=False)
        _run(module, array)
        assert _failure(module) == (
            "Object Store User acc1/user1 creation failed. Error: Operation not "
            "permitted."
        )
        assert array.users == ["acc1/user2"]
        assert list(array.keys) == [KEY_B]

    def test_refused_import_of_a_new_user_keeps_its_message(self):
        array = _Array()
        array.refuse["post_object_store_access_keys"] = REFUSED
        module = _module(imported_key=KEY_A, imported_secret=SECRET)
        _run(module, array)
        assert _failure(module) == (
            "Object Store User acc1/user1 creation failed with imported access "
            "key. Error: Operation not permitted."
        )
        assert array.users == []

    def test_fleet_context_is_passed_to_every_call(self):
        array = _Array(users=["acc1/user1"], keys=[_key(KEY_A, "acc1/user1")])
        module = _module(
            state="keystate", key_name=KEY_A, enable_key=False, context="fb2"
        )
        _run(module, array)
        assert _changed(module) is True
        blade = array.blade
        blade.get_fleets.assert_not_called()
        blade.get_object_store_accounts.assert_called_once_with(
            names=["acc1"], context_names=["fb2"]
        )
        blade.get_object_store_users.assert_called_once_with(
            names=["acc1/user1"], context_names=["fb2"]
        )
        blade.get_object_store_access_keys.assert_called_once_with(
            names=[KEY_A], context_names=["fb2"]
        )
        blade.patch_object_store_access_keys.assert_called_once_with(
            names=[KEY_A],
            object_store_access_key={"enabled": False},
            context_names=["fb2"],
        )

    def test_fleet_member_uses_its_own_name_as_context(self):
        array = _Array(users=["acc1/user1"], keys=[_key(KEY_A, "acc1/user1")])
        array.blade.get_fleets.side_effect = lambda **kw: _ok([_named("fleet1")])
        array.blade.get_arrays.return_value = _ok([_named("fb1")])
        module = _module(state="remove_key", key_name=KEY_A)
        _run(module, array)
        assert _changed(module) is True
        assert module.params["context"] == "fb1"
        array.blade.delete_object_store_access_keys.assert_called_once_with(
            names=[KEY_A], context_names=["fb1"]
        )

    def test_context_is_not_sent_below_rest_2_17(self):
        """Such an array carries the task out itself: the context is its name"""
        array = _Array(users=["acc1/user1"], keys=[_key(KEY_A, "acc1/user1")])
        array.blade.get_arrays.return_value = _ok([_named("fb2")])
        module = _module(state="remove_key", key_name=KEY_A, context="fb2")
        _run(module, array, api_version="2.16")
        assert _changed(module) is True
        array.blade.get_object_store_access_keys.assert_called_once_with(names=[KEY_A])
        array.blade.delete_object_store_access_keys.assert_called_once_with(
            names=[KEY_A]
        )


GENERATED = "PSFBIGENERATED0001"
# the array's message ends in a period, and the reason keeps exactly that one
NOT_DISABLED = "Failed to disable access key {0} of object store user {1}. Error: {2}"


class TestDisabledNewKey:
    """A new access key that the array does not disable is not left enabled."""

    PATCH = "patch_object_store_access_keys"

    # ---------------- a user the task creates ----------------

    def test_new_user_generated_key_not_disabled_removes_the_user(self):
        array = _Array(users=["acc1/user2"], keys=[_key(KEY_B, "acc1/user2")])
        array.refuse[self.PATCH] = REFUSED
        module = _module(access_key=True, enable_key=False)
        _run(module, array)
        assert _failure(module) == (
            NOT_DISABLED.format(GENERATED, "acc1/user1", REFUSED)
            + " Object store user acc1/user1 was created by this task and has "
            "been removed again."
        )
        assert SECRET not in str(module.fail_json.call_args)
        assert array.users == ["acc1/user2"]
        assert list(array.keys) == [KEY_B]
        array.blade.patch_object_store_access_keys.assert_called_once_with(
            names=[GENERATED], object_store_access_key={"enabled": False}
        )
        array.blade.delete_object_store_users.assert_called_once_with(
            ids=["id-of-acc1/user1"]
        )
        array.blade.delete_object_store_access_keys.assert_not_called()

    def test_new_user_imported_key_not_disabled_removes_the_user(self):
        array = _Array()
        array.refuse[self.PATCH] = REFUSED
        module = _module(imported_key=KEY_A, imported_secret=SECRET, enable_key=False)
        _run(module, array)
        assert _failure(module) == (
            NOT_DISABLED.format(KEY_A, "acc1/user1", REFUSED)
            + " Object store user acc1/user1 was created by this task and has "
            "been removed again."
        )
        assert SECRET not in str(module.fail_json.call_args)
        assert array.users == []
        assert array.keys == {}
        array.blade.delete_object_store_users.assert_called_once_with(
            ids=["id-of-acc1/user1"]
        )

    def test_new_realm_user_key_not_disabled_removes_the_user(self):
        array = _Array(accounts=["acc1", "realm1::acc1"], users=["acc1/user1"])
        array.refuse[self.PATCH] = REFUSED
        module = _module(account="realm1::acc1", access_key=True, enable_key=False)
        _run(module, array)
        message = _failure(module)
        assert message.startswith(
            NOT_DISABLED.format("realm1::" + GENERATED, "realm1::acc1/user1", REFUSED)
        )
        assert message.endswith("was created by this task and has been removed again.")
        # the namesake outside the realm is another user
        assert array.users == ["acc1/user1"]
        array.blade.delete_object_store_users.assert_called_once_with(
            ids=["id-of-realm1::acc1/user1"]
        )

    def test_new_user_key_not_disabled_attaches_no_policy(self):
        array = _Array(policies=["pure:policy/object-read"])
        array.refuse[self.PATCH] = REFUSED
        module = _module(
            access_key=True, enable_key=False, policy=["pure:policy/object-read"]
        )
        _run(module, array)
        assert REFUSED in _failure(module)
        assert array.users == []
        attach = array.blade.post_object_store_access_policies_object_store_users
        attach.assert_not_called()

    def test_new_user_key_not_disabled_in_a_fleet_context(self):
        array = _Array()
        array.refuse[self.PATCH] = REFUSED
        module = _module(access_key=True, enable_key=False, context="fb2")
        _run(module, array)
        assert REFUSED in _failure(module)
        array.blade.patch_object_store_access_keys.assert_called_once_with(
            names=[GENERATED],
            object_store_access_key={"enabled": False},
            context_names=["fb2"],
        )
        array.blade.delete_object_store_users.assert_called_once_with(
            ids=["id-of-acc1/user1"], context_names=["fb2"]
        )

    def test_new_user_that_cannot_be_removed_is_reported(self):
        array = _Array()
        array.refuse[self.PATCH] = REFUSED
        array.refuse["delete_object_store_users"] = "User is in use."
        module = _module(access_key=True, enable_key=False)
        _run(module, array)
        assert _failure(module) == (
            NOT_DISABLED.format(GENERATED, "acc1/user1", REFUSED)
            + " Object store user acc1/user1 was created by this task and could "
            "not be removed again, so it is left on the array with that access "
            "key enabled. The access key generated for it was not returned. "
            "Error of the removal: User is in use."
        )
        assert SECRET not in str(module.fail_json.call_args)
        assert array.users == ["acc1/user1"]

    def test_new_user_with_an_imported_key_that_cannot_be_removed_is_reported(self):
        array = _Array()
        array.refuse[self.PATCH] = REFUSED
        array.refuse["delete_object_store_users"] = "User is in use."
        module = _module(imported_key=KEY_A, imported_secret=SECRET, enable_key=False)
        _run(module, array)
        assert _failure(module) == (
            NOT_DISABLED.format(KEY_A, "acc1/user1", REFUSED)
            + " Object store user acc1/user1 was created by this task and could "
            "not be removed again, so it is left on the array with that access "
            "key enabled. Error of the removal: User is in use."
        )
        assert SECRET not in str(module.fail_json.call_args)

    def test_new_user_the_create_answer_does_not_identify_is_not_removed(self):
        array = _Array()
        post_user = array.blade.post_object_store_users.side_effect

        def post(**kwargs):
            post_user(**kwargs)
            return _ok([])

        array.blade.post_object_store_users.side_effect = post
        array.refuse[self.PATCH] = REFUSED
        module = _module(access_key=True, enable_key=False)
        _run(module, array)
        assert _failure(module) == (
            NOT_DISABLED.format(GENERATED, "acc1/user1", REFUSED)
            + " Object store user acc1/user1 was created and is left on the "
            "array with that access key enabled: the answer to the create "
            "request did not identify the user, so it was not removed. The "
            "access key generated for it was not returned."
        )
        array.blade.delete_object_store_users.assert_not_called()
        assert array.users == ["acc1/user1"]

    # ---------------- a user that exists ----------------

    def test_existing_user_generated_key_not_disabled_removes_the_key(self):
        array = _Array(
            users=["acc1/user1", "acc1/user2"], keys=[_key(KEY_B, "acc1/user2")]
        )
        array.refuse[self.PATCH] = REFUSED
        module = _module(access_key=True, enable_key=False)
        _run(module, array)
        assert _failure(module) == (
            NOT_DISABLED.format(GENERATED, "acc1/user1", REFUSED)
            + " The access key was created by this task and has been removed "
            "again."
        )
        assert SECRET not in str(module.fail_json.call_args)
        assert array.users == ["acc1/user1", "acc1/user2"]
        assert list(array.keys) == [KEY_B]
        array.blade.delete_object_store_access_keys.assert_called_once_with(
            names=[GENERATED]
        )
        array.blade.delete_object_store_users.assert_not_called()

    def test_existing_user_second_key_not_disabled_keeps_the_first_key(self):
        array = _Array(users=["acc1/user1"], keys=[_key(KEY_A, "acc1/user1")])
        array.refuse[self.PATCH] = REFUSED
        module = _module(access_key=True, multiple_keys=True, enable_key=False)
        _run(module, array)
        assert REFUSED in _failure(module)
        assert array.keys_of("acc1/user1") == [KEY_A]
        assert array.enabled(KEY_A) is True
        array.blade.delete_object_store_access_keys.assert_called_once_with(
            names=[GENERATED]
        )

    def test_existing_user_named_in_another_letter_case_keeps_user_and_key(self):
        """The array matches names without regard to case: the user exists"""
        array = _Array(users=["acc1/user1"], keys=[_key(KEY_A, "acc1/user1")])
        array.refuse[self.PATCH] = REFUSED
        module = _module(
            name="USER1",
            account="ACC1",
            access_key=True,
            multiple_keys=True,
            enable_key=False,
        )
        _run(module, array)
        assert _failure(module) == (
            NOT_DISABLED.format(GENERATED, "acc1/USER1", REFUSED)
            + " The access key was created by this task and has been removed "
            "again."
        )
        assert array.users == ["acc1/user1"]
        assert array.keys_of("acc1/user1") == [KEY_A]
        array.blade.delete_object_store_users.assert_not_called()
        array.blade.delete_object_store_access_keys.assert_called_once_with(
            names=[GENERATED]
        )

    def test_existing_user_imported_key_not_disabled_removes_the_key(self):
        array = _Array(users=["acc1/user1"])
        array.refuse[self.PATCH] = REFUSED
        module = _module(imported_key=KEY_A, imported_secret=SECRET, enable_key=False)
        _run(module, array)
        assert _failure(module) == (
            NOT_DISABLED.format(KEY_A, "acc1/user1", REFUSED)
            + " The access key was created by this task and has been removed "
            "again."
        )
        assert SECRET not in str(module.fail_json.call_args)
        assert array.users == ["acc1/user1"]
        assert array.keys == {}
        array.blade.delete_object_store_access_keys.assert_called_once_with(
            names=[KEY_A]
        )
        # the next run imports and disables the key: nothing was left half done
        del array.refuse[self.PATCH]
        module = _module(imported_key=KEY_A, imported_secret=SECRET, enable_key=False)
        _run(module, array)
        assert _changed(module) is True
        assert array.enabled(KEY_A) is False

    def test_existing_realm_user_key_not_disabled_removes_the_realm_key(self):
        # the same access key ID outside any realm and in realm1
        array = _Array(
            accounts=["acc1", "realm1::acc1"],
            users=["acc1/user1", "realm1::acc1/user1"],
            keys=[
                _key(KEY_A, "acc1/user1"),
                _key("realm1::" + KEY_A, "realm1::acc1/user1"),
            ],
        )
        array.refuse[self.PATCH] = REFUSED
        module = _module(
            account="realm1::acc1",
            access_key=True,
            multiple_keys=True,
            enable_key=False,
        )
        _run(module, array)
        assert _failure(module).startswith(
            NOT_DISABLED.format("realm1::" + GENERATED, "realm1::acc1/user1", REFUSED)
        )
        assert sorted(array.keys) == sorted([KEY_A, "realm1::" + KEY_A])
        array.blade.delete_object_store_access_keys.assert_called_once_with(
            names=["realm1::" + GENERATED]
        )

    def test_existing_user_key_not_disabled_in_a_fleet_context(self):
        array = _Array(users=["acc1/user1"])
        array.refuse[self.PATCH] = REFUSED
        module = _module(access_key=True, enable_key=False, context="fb2")
        _run(module, array)
        assert REFUSED in _failure(module)
        array.blade.patch_object_store_access_keys.assert_called_once_with(
            names=[GENERATED],
            object_store_access_key={"enabled": False},
            context_names=["fb2"],
        )
        array.blade.delete_object_store_access_keys.assert_called_once_with(
            names=[GENERATED], context_names=["fb2"]
        )

    def test_existing_user_key_that_cannot_be_removed_is_reported(self):
        array = _Array(users=["acc1/user1"])
        array.refuse[self.PATCH] = REFUSED
        array.refuse["delete_object_store_access_keys"] = "Key is in use."
        module = _module(access_key=True, enable_key=False)
        _run(module, array)
        assert _failure(module) == (
            NOT_DISABLED.format(GENERATED, "acc1/user1", REFUSED)
            + " The access key was created by this task and could not be removed "
            "again, so it is left on the array enabled. Its secret access key "
            "was not returned. Error of the removal: Key is in use."
        )
        assert SECRET not in str(module.fail_json.call_args)
        assert array.keys_of("acc1/user1") == [GENERATED]

    def test_existing_user_imported_key_that_cannot_be_removed_is_reported(self):
        array = _Array(users=["acc1/user1"])
        array.refuse[self.PATCH] = REFUSED
        array.refuse["delete_object_store_access_keys"] = "Key is in use."
        module = _module(imported_key=KEY_A, imported_secret=SECRET, enable_key=False)
        _run(module, array)
        assert _failure(module) == (
            NOT_DISABLED.format(KEY_A, "acc1/user1", REFUSED)
            + " The access key was created by this task and could not be removed "
            "again, so it is left on the array enabled. Error of the removal: "
            "Key is in use."
        )
        assert SECRET not in str(module.fail_json.call_args)

    def test_refusal_without_a_message_from_the_array(self):
        array = _Array(users=["acc1/user1"])
        refused = Mock(spec=["status_code", "errors"])
        refused.status_code = 500
        refused.errors = []
        array.blade.patch_object_store_access_keys.side_effect = lambda **kw: refused
        module = _module(access_key=True, enable_key=False)
        _run(module, array)
        assert _failure(module) == (
            "Failed to disable access key " + GENERATED + " of object store user "
            "acc1/user1. Error: Unknown error. The access key was created by this "
            "task and has been removed again."
        )
        assert array.keys == {}

    # ---------------- what stays as it was ----------------

    @pytest.mark.parametrize("users", [[], ["acc1/user1"]])
    @pytest.mark.parametrize(
        "key,name",
        [
            ({"access_key": True}, GENERATED),
            ({"imported_key": KEY_A, "imported_secret": SECRET}, KEY_A),
        ],
    )
    def test_accepted_disable_removes_nothing(self, key, name, users):
        array = _Array(users=users)
        module = _module(enable_key=False, **key)
        _run(module, array)
        assert _changed(module) is True
        assert array.users == ["acc1/user1"]
        assert array.enabled(name) is False
        array.blade.patch_object_store_access_keys.assert_called_once_with(
            names=[name], object_store_access_key={"enabled": False}
        )
        array.blade.delete_object_store_users.assert_not_called()
        array.blade.delete_object_store_access_keys.assert_not_called()

    @pytest.mark.parametrize("users", [[], ["acc1/user1"]])
    @pytest.mark.parametrize(
        "key,name",
        [
            ({"access_key": True}, GENERATED),
            ({"imported_key": KEY_A, "imported_secret": SECRET}, KEY_A),
        ],
    )
    def test_enabled_key_is_never_patched(self, key, name, users):
        """A task that wants the key enabled does not meet the refusal"""
        array = _Array(users=users)
        array.refuse[self.PATCH] = REFUSED
        module = _module(**key)
        _run(module, array)
        assert _changed(module) is True
        assert array.enabled(name) is True
        array.blade.patch_object_store_access_keys.assert_not_called()

    @pytest.mark.parametrize("users", [[], ["acc1/user1"]])
    @pytest.mark.parametrize(
        "key",
        [{"access_key": True}, {"imported_key": KEY_A, "imported_secret": SECRET}],
    )
    def test_check_mode_sends_nothing(self, key, users):
        array = _Array(users=users)
        array.refuse[self.PATCH] = REFUSED
        module = _module(check_mode=True, enable_key=False, **key)
        _run(module, array)
        assert _changed(module) is True
        _no_writes(array.blade)

    @pytest.mark.parametrize("users", [[], ["acc1/user1"]])
    def test_disable_carries_no_context_below_rest_2_17(self, users):
        array = _Array(users=users)
        array.blade.get_arrays.return_value = _ok([_named("fb2")])
        module = _module(access_key=True, enable_key=False, context="fb2")
        _run(module, array, api_version="2.16")
        assert _changed(module) is True
        array.blade.patch_object_store_access_keys.assert_called_once_with(
            names=[GENERATED], object_store_access_key={"enabled": False}
        )

    def test_disabled_generated_key_is_returned_as_disabled(self):
        array = _Array(users=["acc1/user1"])
        module = _module(access_key=True, enable_key=False)
        _run(module, array)
        facts = _facts(module)["fb_s3user"]
        assert facts["enabled"] is False
        assert facts["access_id"] == GENERATED
        assert facts["access_key"] == SECRET


class TestKeyStates:
    """state=keystate and state=remove_key on the user's own access key."""

    def test_disable_key(self):
        array = _Array(users=["acc1/user1"], keys=[_key(KEY_A, "acc1/user1")])
        module = _module(state="keystate", key_name=KEY_A, enable_key=False)
        _run(module, array)
        assert _changed(module) is True
        assert array.enabled(KEY_A) is False
        array.blade.patch_object_store_access_keys.assert_called_once_with(
            names=[KEY_A], object_store_access_key={"enabled": False}
        )

    def test_disable_key_is_idempotent(self):
        array = _Array(
            users=["acc1/user1"], keys=[_key(KEY_A, "acc1/user1", enabled=False)]
        )
        module = _module(state="keystate", key_name=KEY_A, enable_key=False)
        _run(module, array)
        assert _changed(module) is False
        _no_writes(array.blade)

    def test_enable_key(self):
        array = _Array(
            users=["acc1/user1"], keys=[_key(KEY_A, "acc1/user1", enabled=False)]
        )
        module = _module(state="keystate", key_name=KEY_A, enable_key=True)
        _run(module, array)
        assert _changed(module) is True
        assert array.enabled(KEY_A) is True

    def test_keystate_check_mode_predicts_the_change(self):
        array = _Array(users=["acc1/user1"], keys=[_key(KEY_A, "acc1/user1")])
        module = _module(
            check_mode=True, state="keystate", key_name=KEY_A, enable_key=False
        )
        _run(module, array)
        assert _changed(module) is True
        assert array.enabled(KEY_A) is True
        _no_writes(array.blade)

    def test_keystate_check_mode_unchanged_when_already_in_state(self):
        array = _Array(
            users=["acc1/user1"], keys=[_key(KEY_A, "acc1/user1", enabled=False)]
        )
        module = _module(
            check_mode=True, state="keystate", key_name=KEY_A, enable_key=False
        )
        _run(module, array)
        assert _changed(module) is False
        array.blade.get_object_store_access_keys.assert_called_once_with(names=[KEY_A])
        _no_writes(array.blade)

    def test_keystate_failure_reports_the_array_message(self):
        array = _Array(users=["acc1/user1"], keys=[_key(KEY_A, "acc1/user1")])
        array.refuse["patch_object_store_access_keys"] = REFUSED
        module = _module(state="keystate", key_name=KEY_A, enable_key=False)
        _run(module, array)
        assert REFUSED in _failure(module)

    def test_keystate_fails_when_the_key_does_not_exist(self):
        array = _Array(users=["acc1/user1"], keys=[_key(KEY_A, "acc1/user1")])
        for check_mode in (False, True):
            module = _module(
                check_mode=check_mode,
                state="keystate",
                key_name=KEY_NONE,
                enable_key=False,
            )
            _run(module, array)
            message = _failure(module)
            assert KEY_NONE in message
            assert "does not exist" in message
        _no_writes(array.blade)

    def test_keystate_fails_when_the_user_does_not_exist(self):
        array = _Array(users=["acc1/user2"], keys=[_key(KEY_A, "acc1/user2")])
        module = _module(state="keystate", key_name=KEY_A, enable_key=False)
        _run(module, array)
        assert "Object Store User acc1/user1 does not exist" in _failure(module)
        array.blade.get_object_store_access_keys.assert_not_called()
        _no_writes(array.blade)

    def test_keystate_requires_key_name(self):
        array = _Array(users=["acc1/user1"])
        ansible_module = _run(_module(), array)
        required_if = ansible_module.call_args[1]["required_if"]
        assert ["state", "keystate", ["key_name"]] in required_if
        assert ["state", "remove_key", ["key_name"]] in required_if

    def test_remove_key(self):
        array = _Array(
            users=["acc1/user1"],
            keys=[_key(KEY_A, "acc1/user1"), _key(KEY_B, "acc1/user1")],
        )
        module = _module(state="remove_key", key_name=KEY_A)
        _run(module, array)
        assert _changed(module) is True
        assert array.keys_of("acc1/user1") == [KEY_B]
        array.blade.delete_object_store_access_keys.assert_called_once_with(
            names=[KEY_A]
        )

    def test_remove_key_check_mode(self):
        array = _Array(users=["acc1/user1"], keys=[_key(KEY_A, "acc1/user1")])
        module = _module(check_mode=True, state="remove_key", key_name=KEY_A)
        _run(module, array)
        assert _changed(module) is True
        assert array.keys_of("acc1/user1") == [KEY_A]
        _no_writes(array.blade)

    def test_remove_key_is_idempotent(self):
        array = _Array(users=["acc1/user1"], keys=[_key(KEY_B, "acc1/user1")])
        module = _module(state="remove_key", key_name=KEY_A)
        _run(module, array)
        assert _changed(module) is False
        _no_writes(array.blade)

    def test_remove_key_of_a_missing_user_is_unchanged(self):
        array = _Array()
        module = _module(state="remove_key", key_name=KEY_A)
        _run(module, array)
        assert _changed(module) is False
        _no_writes(array.blade)

    def test_remove_key_failure_reports_the_array_message(self):
        array = _Array(users=["acc1/user1"], keys=[_key(KEY_A, "acc1/user1")])
        array.refuse["delete_object_store_access_keys"] = REFUSED
        module = _module(state="remove_key", key_name=KEY_A)
        _run(module, array)
        assert REFUSED in _failure(module)


class TestKeyOwnership:
    """key_name only ever reaches an access key of the user the task names."""

    def _two_users(self):
        return _Array(
            users=["acc1/user1", "acc1/user2"],
            keys=[_key(KEY_A, "acc1/user1"), _key(KEY_B, "acc1/user2")],
        )

    def test_keystate_refuses_another_users_key(self):
        array = self._two_users()
        module = _module(state="keystate", key_name=KEY_B, enable_key=False)
        _run(module, array)
        message = _failure(module)
        assert "belongs to object store user acc1/user2" in message
        assert "not to acc1/user1" in message
        assert array.enabled(KEY_B) is True
        _no_writes(array.blade)

    def test_keystate_refuses_another_users_key_in_check_mode(self):
        array = self._two_users()
        module = _module(
            check_mode=True, state="keystate", key_name=KEY_B, enable_key=False
        )
        _run(module, array)
        assert "belongs to object store user acc1/user2" in _failure(module)
        _no_writes(array.blade)

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_remove_key_leaves_another_users_key(self, check_mode):
        """The user of the task has no such key: nothing to remove"""
        array = self._two_users()
        module = _module(check_mode=check_mode, state="remove_key", key_name=KEY_B)
        _run(module, array)
        assert _changed(module) is False
        module.exit_json.assert_called_once_with(changed=False)
        assert _warnings(module) == [
            "The access key that key_name names belongs to object store user "
            "acc1/user2, not to acc1/user1. Nothing was removed."
        ]
        assert array.keys_of("acc1/user2") == [KEY_B]
        _no_writes(array.blade)

    @pytest.mark.parametrize("state", ["remove_key", "keystate"])
    def test_namesake_user_of_another_account_is_another_user(self, state):
        array = _Array(
            accounts=["acc1", "acc2"],
            users=["acc1/user1", "acc2/user1"],
            keys=[_key(KEY_A, "acc2/user1")],
        )
        module = _module(state=state, key_name=KEY_A, enable_key=False)
        _run(module, array)
        told = "belongs to object store user acc2/user1"
        if state == "keystate":
            assert told in _failure(module)
        else:
            assert _changed(module) is False
            assert told in _warnings(module)[0]
        assert array.keys_of("acc2/user1") == [KEY_A]
        assert array.enabled(KEY_A) is True
        _no_writes(array.blade)

    def test_owner_is_compared_without_regard_to_case(self):
        array = _Array(users=["acc1/user1"], keys=[_key(KEY_A, "acc1/user1")])
        module = _module(
            name="USER1", state="keystate", key_name=KEY_A, enable_key=False
        )
        _run(module, array)
        assert _changed(module) is True
        assert array.enabled(KEY_A) is False

    def test_key_count_is_taken_without_regard_to_case(self):
        array = _Array(users=["acc1/user1"], keys=[_key(KEY_A, "acc1/user1")])
        module = _module(name="USER1", access_key=True)
        _run(module, array)
        assert _changed(module) is False
        assert array.keys_of("acc1/user1") == [KEY_A]
        _no_writes(array.blade)

    def test_import_owner_is_compared_without_regard_to_case(self):
        array = _Array(users=["acc1/user1"], keys=[_key(KEY_A, "acc1/user1")])
        module = _module(name="USER1", imported_key=KEY_A, imported_secret=SECRET)
        _run(module, array)
        assert _changed(module) is False
        assert _warnings(module) == []


class TestRealmKeyNames:
    """An access key is addressed in the realm of the account of the task."""

    def test_keystate_with_a_bare_id_reaches_the_realm_key(self):
        array = _twins()
        module = _module(
            account="realm1::acc1", state="keystate", key_name=KEY_A, enable_key=False
        )
        _run(module, array)
        assert _changed(module) is True
        assert array.enabled("realm1::" + KEY_A) is False
        assert array.enabled(KEY_A) is True
        array.blade.patch_object_store_access_keys.assert_called_once_with(
            names=["realm1::" + KEY_A], object_store_access_key={"enabled": False}
        )

    def test_keystate_with_a_bare_id_check_mode(self):
        array = _twins()
        module = _module(
            check_mode=True,
            account="realm1::acc1",
            state="keystate",
            key_name=KEY_A,
            enable_key=False,
        )
        _run(module, array)
        assert _changed(module) is True
        array.blade.get_object_store_access_keys.assert_called_once_with(
            names=["realm1::" + KEY_A]
        )
        _no_writes(array.blade)

    def test_remove_key_with_a_bare_id_removes_the_realm_key(self):
        array = _twins()
        module = _module(account="realm1::acc1", state="remove_key", key_name=KEY_A)
        _run(module, array)
        assert _changed(module) is True
        assert array.keys_of("realm1::acc1/user1") == []
        assert array.keys_of("acc1/user1") == [KEY_A]
        array.blade.delete_object_store_access_keys.assert_called_once_with(
            names=["realm1::" + KEY_A]
        )

    def test_bare_id_without_an_array_level_namesake(self):
        array = _Array(
            accounts=["realm1::acc1"],
            users=["realm1::acc1/user1"],
            keys=[_key("realm1::" + KEY_A, "realm1::acc1/user1")],
        )
        module = _module(
            account="realm1::acc1", state="keystate", key_name=KEY_A, enable_key=False
        )
        _run(module, array)
        assert _changed(module) is True
        assert array.enabled("realm1::" + KEY_A) is False
        module = _module(account="realm1::acc1", state="remove_key", key_name=KEY_A)
        _run(module, array)
        assert _changed(module) is True
        assert array.keys == {}

    def test_full_key_name_still_works(self):
        array = _twins()
        module = _module(
            account="realm1::acc1",
            state="keystate",
            key_name="realm1::" + KEY_A,
            enable_key=False,
        )
        _run(module, array)
        assert _changed(module) is True
        assert array.enabled("realm1::" + KEY_A) is False
        assert array.enabled(KEY_A) is True

    def test_realm_prefix_is_matched_without_regard_to_case(self):
        array = _twins()
        module = _module(
            account="realm1::acc1", state="remove_key", key_name="REALM1::" + KEY_A
        )
        _run(module, array)
        assert _changed(module) is True
        assert module.params["key_name"] == "realm1::" + KEY_A
        assert array.keys_of("realm1::acc1/user1") == []

    def test_array_level_user_keeps_the_bare_id(self):
        array = _twins()
        module = _module(state="keystate", key_name=KEY_A, enable_key=False)
        _run(module, array)
        assert _changed(module) is True
        assert array.enabled(KEY_A) is False
        assert array.enabled("realm1::" + KEY_A) is True

    def test_realm_key_name_is_refused_for_an_array_level_user(self):
        array = _twins()
        for check_mode in (False, True):
            module = _module(
                check_mode=check_mode, state="keystate", key_name="realm1::" + KEY_A
            )
            _run(module, array)
            message = _failure(module)
            assert "cannot belong to object store user acc1/user1" in message
            assert "not in a realm" in message
        array.blade.get_object_store_access_keys.assert_not_called()
        assert array.keys_of("realm1::acc1/user1") == ["realm1::" + KEY_A]
        _no_writes(array.blade)

    def test_key_name_of_another_realm_is_refused(self):
        array = _twins()
        module = _module(
            check_mode=True,
            account="realm1::acc1",
            state="keystate",
            key_name="other::" + KEY_A,
        )
        _run(module, array)
        message = _failure(module)
        assert "cannot belong to object store user realm1::acc1/user1" in message
        assert "realm1::<access key ID>" in message
        array.blade.get_object_store_access_keys.assert_not_called()

    def test_key_name_is_ignored_for_other_states(self):
        array = _Array(users=["acc1/user1"])
        module = _module(key_name="realm1::" + KEY_A)
        _run(module, array)
        assert _changed(module) is False
        assert module.params["key_name"] == "realm1::" + KEY_A

    def test_new_realm_user_imports_a_bare_id_into_the_realm(self):
        array = _Array(accounts=["realm1::acc1"])
        module = _module(
            account="realm1::acc1", imported_key=KEY_A, imported_secret=SECRET
        )
        _run(module, array)
        assert _changed(module) is True
        array.blade.post_object_store_access_keys.assert_called_once_with(
            names=["realm1::" + KEY_A],
            object_store_access_key={
                "user": {"name": "realm1::acc1/user1"},
                "secret_access_key": SECRET,
            },
        )
        assert array.keys_of("realm1::acc1/user1") == ["realm1::" + KEY_A]

    def test_existing_realm_user_imports_an_id_that_exists_outside_the_realm(self):
        array = _Array(
            accounts=["acc1", "realm1::acc1"],
            users=["acc1/user1", "realm1::acc1/user1"],
            keys=[_key(KEY_A, "acc1/user1")],
        )
        module = _module(
            account="realm1::acc1", imported_key=KEY_A, imported_secret=SECRET
        )
        _run(module, array)
        assert _changed(module) is True
        assert _warnings(module) == []
        assert array.keys_of("realm1::acc1/user1") == ["realm1::" + KEY_A]
        assert array.keys_of("acc1/user1") == [KEY_A]

    def test_realm_import_is_idempotent_with_either_form(self):
        array = _twins()
        for imported_key in (KEY_A, "realm1::" + KEY_A):
            module = _module(
                account="realm1::acc1",
                imported_key=imported_key,
                imported_secret=SECRET,
            )
            _run(module, array)
            assert _changed(module) is False
            assert _warnings(module) == []
        _no_writes(array.blade)

    def test_import_of_a_key_of_another_scope_is_refused(self):
        cases = (
            ("acc1", "realm1::" + KEY_B, "not in a realm"),
            ("realm1::acc1", "other::" + KEY_B, "realm1::<access key ID>"),
        )
        for name in ("user1", "user9"):
            for account, imported_key, reason in cases:
                for check_mode in (False, True):
                    array = _twins()
                    module = _module(
                        check_mode=check_mode,
                        name=name,
                        account=account,
                        imported_key=imported_key,
                        imported_secret=SECRET,
                    )
                    _run(module, array)
                    message = _failure(module)
                    assert "cannot belong to object store user" in message
                    assert reason in message
                    _no_writes(array.blade)

    def test_ignored_imported_key_is_not_checked(self):
        array = _Array()
        module = _module(
            access_key=True, imported_key="realm1::" + KEY_A, imported_secret=SECRET
        )
        _run(module, array)
        assert _changed(module) is True
        assert array.keys_of("acc1/user1") == ["PSFBIGENERATED0001"]

    def test_new_user_cannot_import_a_key_another_user_holds(self):
        for account in ("acc1", "realm1::acc1"):
            for check_mode in (False, True):
                array = _twins()
                module = _module(
                    check_mode=check_mode,
                    name="user9",
                    account=account,
                    imported_key=KEY_A,
                    imported_secret=SECRET,
                )
                _run(module, array)
                message = _failure(module)
                assert "already belongs to object store user" in message
                assert account + "/user1" in message
                assert account + "/user9" not in array.users
                _no_writes(array.blade)


class TestOneName:
    """A task names one account, one user and one access key."""

    def _two_keys(self):
        return _Array(
            users=["acc1/user1", "acc1/user2"],
            keys=[_key(KEY_A, "acc1/user1"), _key(KEY_B, "acc1/user1")],
        )

    def test_list_of_key_names_is_refused(self):
        for check_mode in (False, True):
            array = self._two_keys()
            module = _module(
                check_mode=check_mode,
                state="keystate",
                key_name=KEY_A + "," + KEY_B,
                enable_key=False,
            )
            _run(module, array)
            assert "key_name names more than one object" in _failure(module)
            array.blade.get_object_store_accounts.assert_not_called()
            array.blade.get_object_store_access_keys.assert_not_called()
            _no_writes(array.blade)
            assert array.keys_of("acc1/user1") == [KEY_A, KEY_B]
            assert array.enabled(KEY_A) is True
            assert array.enabled(KEY_B) is True

    def test_list_of_key_names_in_a_realm_is_refused(self):
        array = _twins()
        key_name = KEY_A + "," + KEY_A
        module = _module(
            check_mode=True, account="realm1::acc1", state="keystate", key_name=key_name
        )
        _run(module, array)
        assert "key_name names more than one object" in _failure(module)
        assert module.params["key_name"] == key_name
        array.blade.get_object_store_access_keys.assert_not_called()
        _no_writes(array.blade)

    def test_list_of_user_names_is_refused(self):
        for state in ("keystate", "present"):
            for check_mode in (False, True):
                array = _Array(users=["acc1/user1", "acc1/user2"])
                module = _module(
                    check_mode=check_mode,
                    state=state,
                    name="user1,acc1/user2",
                    key_name=KEY_A,
                )
                _run(module, array)
                assert "name names more than one object" in _failure(module)
                array.blade.get_object_store_users.assert_not_called()
                _no_writes(array.blade)
                assert array.users == ["acc1/user1", "acc1/user2"]

    def test_list_of_new_user_names_is_refused(self):
        for check_mode in (False, True):
            array = _Array()
            module = _module(check_mode=check_mode, name="user1,acc1/user2")
            _run(module, array)
            assert "name names more than one object" in _failure(module)
            _no_writes(array.blade)
            assert array.users == []

    def test_list_of_accounts_is_refused(self):
        array = _Array(accounts=["acc1", "acc2"], users=["acc1/user1"])
        module = _module(check_mode=True, account="acc1,acc2", state="present")
        _run(module, array)
        assert "account names more than one object" in _failure(module)
        array.blade.get_object_store_accounts.assert_not_called()
        _no_writes(array.blade)

    def test_list_of_imported_keys_is_refused(self):
        for users in (["acc1/user1"], []):
            for check_mode in (False, True):
                array = _Array(users=users)
                module = _module(
                    check_mode=check_mode,
                    imported_key=KEY_A + "," + KEY_B,
                    imported_secret=SECRET,
                )
                _run(module, array)
                assert "imported_key names more than one object" in _failure(module)
                array.blade.get_object_store_access_keys.assert_not_called()
                _no_writes(array.blade)

    def test_empty_names_are_refused(self):
        cases = (
            (dict(name=""), "name must not be empty."),
            (dict(name="  "), "name must not be empty."),
            (dict(account=""), "account must not be empty."),
            (dict(state="keystate", key_name=""), "key_name must not be empty."),
            (dict(state="keystate", key_name=" "), "key_name must not be empty."),
            (dict(state="remove_key", key_name=None), "key_name must not be empty."),
            (
                dict(account="realm1::acc1", state="keystate", key_name=""),
                "key_name must not be empty.",
            ),
            (
                dict(account="realm1::acc1", state="keystate", key_name="realm1::"),
                "key_name must hold an access key ID.",
            ),
        )
        for overrides, message in cases:
            array = _twins()
            module = _module(check_mode=True, **overrides)
            _run(module, array)
            assert _failure(module) == message
            array.blade.get_object_store_users.assert_not_called()
            array.blade.get_object_store_access_keys.assert_not_called()
            _no_writes(array.blade)

    def test_pattern_names_are_refused(self):
        cases = (
            (dict(state="present", name="user*"), "name"),
            (dict(state="present", account="acc*"), "account"),
            (dict(state="present", name="*"), "name"),
            (dict(state="keystate", key_name="PSFBI*"), "key_name"),
            (dict(state="keystate", key_name="*", enable_key=False), "key_name"),
            (dict(imported_key="PSFBI*", imported_secret=SECRET), "imported_key"),
        )
        for overrides, option in cases:
            for check_mode in (False, True):
                array = _Array(
                    users=["acc1/user1", "acc1/user2"],
                    keys=[_key(KEY_A, "acc1/user1"), _key(KEY_B, "acc1/user2")],
                )
                module = _module(check_mode=check_mode, **overrides)
                _run(module, array)
                message = _failure(module)
                assert message.startswith(option + " names more than one object")
                assert "* as a pattern" in message
                array.blade.get_object_store_users.assert_not_called()
                array.blade.get_object_store_access_keys.assert_not_called()
                _no_writes(array.blade)
                assert array.users == ["acc1/user1", "acc1/user2"]
                assert sorted(array.keys) == [KEY_A, KEY_B]


class TestPolicies:
    """The policies of a task are settled before anything is written."""

    READ = "pure:policy/object-read"

    def _array(self, users=()):
        return _Array(
            accounts=["acc1", "acc2", "realm1::acc1"],
            users=users,
            policies=[self.READ, "acc1/pol1", "acc2/pol1", "realm1::acc1/pol1"],
        )

    def _refused(self, message, account="acc1", users=(), **overrides):
        """Run a task that must fail before any write, in both modes."""
        for check_mode in (False, True):
            array = self._array(users=users)
            module = _module(check_mode=check_mode, account=account, **overrides)
            _run(module, array)
            assert message in _failure(module)
            assert _warnings(module) == []
            _no_writes(array.blade)
            assert array.users == list(users)
            assert array.attached == set()

    def test_unknown_policy_fails_before_the_user_is_created(self):
        self._refused(
            "Access policy acc1/nope does not exist. Nothing was changed.",
            policy=["acc1/nope"],
        )
        self._refused(
            "Access policy realm1::acc1/nope does not exist. Nothing was changed.",
            account="realm1::acc1",
            policy=["realm1::acc1/nope"],
        )

    def test_one_unknown_policy_stops_the_whole_task(self):
        for policy in ([self.READ, "acc1/nope"], ["acc1/nope", self.READ]):
            self._refused(
                "Access policy acc1/nope does not exist.",
                policy=policy,
                access_key=True,
            )

    def test_unknown_policy_names_the_realm_form(self):
        hint = "A policy of an account in a realm is named realm::account/policy."
        self._refused(hint, account="realm1::acc1", policy=["acc9/pol1"])
        for account, policy in (
            ("realm1::acc1", "realm1::acc1/nope"),
            ("realm1::acc1", "pure:policy/nope"),
            ("acc1", "acc1/nope"),
        ):
            array = self._array()
            module = _module(account=account, policy=[policy])
            _run(module, array)
            assert hint not in _failure(module)

    def test_policy_of_another_account_fails_before_the_user_is_created(self):
        self._refused(
            "Access policy acc2/pol1 cannot be attached to object store user "
            "acc1/user1: it belongs to object store account acc2.",
            policy=["acc2/pol1"],
        )

    def test_policy_outside_the_realm_of_the_user_is_refused(self):
        self._refused(
            "Access policy acc1/pol1 cannot be attached to object store user "
            "realm1::acc1/user1: it belongs to object store account acc1.",
            account="realm1::acc1",
            policy=["acc1/pol1"],
        )
        self._refused(
            "Access policy realm1::acc1/pol1 cannot be attached to object store user "
            "acc1/user1: it belongs to object store account realm1::acc1.",
            policy=[self.READ, "realm1::acc1/pol1"],
        )

    def test_existing_user_gets_the_same_check(self):
        users = ["acc1/user1"]
        self._refused("acc1/nope does not exist", users=users, policy=["acc1/nope"])
        self._refused(
            "it belongs to object store account acc2",
            users=users,
            policy=["acc2/pol1"],
        )

    def test_existing_user_with_valid_policies_is_unchanged(self):
        array = self._array(users=["acc1/user1"])
        module = _module(policy=[self.READ, "acc1/pol1"])
        _run(module, array)
        assert _changed(module) is False
        _no_writes(array.blade)
        assert array.attached == set()

    def test_policy_an_existing_user_holds_is_not_read_again(self):
        for check_mode in (False, True):
            array = self._array(users=["acc1/user1"])
            array.attached = set(
                [("acc1/user1", self.READ), ("acc1/user1", "acc1/pol1")]
            )
            array.refuse["get_object_store_access_policies"] = REFUSED
            module = _module(
                check_mode=check_mode, policy=[self.READ.upper(), "ACC1/Pol1"]
            )
            _run(module, array)
            assert _changed(module) is False
            array.blade.get_object_store_access_policies.assert_not_called()
            members = array.blade.get_object_store_users_object_store_access_policies
            members.assert_called_once_with(member_names=["acc1/user1"])
            _no_writes(array.blade)

    def test_existing_user_only_the_entries_it_does_not_hold_are_checked(self):
        for check_mode in (False, True):
            array = self._array(users=["acc1/user1"])
            array.attached = set([("acc1/user1", self.READ)])
            module = _module(
                check_mode=check_mode, policy=[self.READ, "acc1/nope", "acc2/pol1"]
            )
            _run(module, array)
            assert "Access policy acc1/nope does not exist." in _failure(module)
            array.blade.get_object_store_access_policies.assert_called_once_with(
                names=["acc1/nope"]
            )
            _no_writes(array.blade)
            assert array.attached == set([("acc1/user1", self.READ)])

    def test_task_without_policies_reads_no_policy(self):
        for users in ([], ["acc1/user1"]):
            for policy in (None, []):
                for check_mode in (False, True):
                    array = self._array(users=users)
                    for method in (
                        "get_object_store_access_policies",
                        "get_object_store_users_object_store_access_policies",
                    ):
                        array.refuse[method] = REFUSED
                    module = _module(check_mode=check_mode, policy=policy)
                    _run(module, array)
                    assert _changed(module) is (not users)
                    blade = array.blade
                    blade.get_object_store_access_policies.assert_not_called()
                    members = blade.get_object_store_users_object_store_access_policies
                    members.assert_not_called()
                    blade.get_realms.assert_not_called()

    def test_existing_user_passes_the_fleet_context_to_the_policy_reads(self):
        array = self._array(users=["acc1/user1"])
        module = _module(policy=[self.READ], context="fb2")
        _run(module, array)
        assert _changed(module) is False
        members = array.blade.get_object_store_users_object_store_access_policies
        members.assert_called_once_with(
            member_names=["acc1/user1"], context_names=["fb2"]
        )
        array.blade.get_object_store_access_policies.assert_called_once_with(
            names=[self.READ], context_names=["fb2"]
        )

    def test_check_mode_reads_the_policies_and_sends_nothing(self):
        array = self._array()
        module = _module(check_mode=True, policy=[self.READ, "acc1/pol1"])
        _run(module, array)
        assert _changed(module) is True
        assert array.blade.get_object_store_access_policies.call_count == 2
        _no_writes(array.blade)

    def test_a_policy_named_twice_is_attached_once(self):
        array = self._array()
        module = _module(policy=[self.READ, self.READ.upper(), "ACC1/Pol1"])
        _run(module, array)
        assert _changed(module) is True
        assert array.attached == set(
            [("acc1/user1", self.READ), ("acc1/user1", "acc1/pol1")]
        )
        attach = array.blade.post_object_store_access_policies_object_store_users
        assert attach.call_count == 2

    def test_answer_without_a_policy_is_a_missing_policy(self):
        array = self._array()
        array.blade.get_object_store_access_policies.side_effect = lambda **kw: _ok()
        module = _module(policy=[self.READ])
        _run(module, array)
        assert "Access policy pure:policy/object-read does not exist" in _failure(
            module
        )
        _no_writes(array.blade)

    def test_list_or_pattern_in_a_policy_entry_is_refused(self):
        cases = (
            ["pure:policy/object-read,pure:policy/object-list"],
            [self.READ, "pure:policy/object-*"],
            ["*"],
        )
        for policy in cases:
            for users in ([], ["acc1/user1"]):
                for check_mode in (False, True):
                    array = self._array(users=users)
                    module = _module(check_mode=check_mode, policy=policy)
                    _run(module, array)
                    message = _failure(module)
                    assert "names more than one object" in message
                    assert message.startswith("policy entry " + policy[-1])
                    array.blade.get_object_store_accounts.assert_not_called()
                    array.blade.get_object_store_access_policies.assert_not_called()
                    _no_writes(array.blade)

    def test_empty_policy_entry_is_refused(self):
        for policy in ([""], [self.READ, " "], [None]):
            array = self._array()
            module = _module(check_mode=True, policy=policy)
            _run(module, array)
            assert _failure(module) == "policy must not hold an empty entry."
            array.blade.get_object_store_accounts.assert_not_called()

    def test_policy_is_not_looked_at_in_other_states(self):
        array = self._array(users=["acc1/user1"])
        module = _module(state="absent", policy=["acc1/nope,*"])
        _run(module, array)
        assert _changed(module) is True
        array.blade.get_object_store_access_policies.assert_not_called()
        assert array.users == []

    def test_refused_attach_removes_the_user_again(self):
        array = self._array()
        array.refuse["post_object_store_access_policies_object_store_users"] = REFUSED
        module = _module(access_key=True, policy=[self.READ])
        _run(module, array)
        assert _failure(module) == (
            "Failed to add policy pure:policy/object-read to account user "
            "acc1/user1. Error: " + REFUSED + ". Object store user acc1/user1 "
            "was created by this task and has been removed again."
        )
        assert _warnings(module) == []
        assert array.users == []
        assert array.keys == {}
        array.blade.delete_object_store_users.assert_called_once_with(
            ids=["id-of-acc1/user1"]
        )

    def test_rollback_removes_only_the_user_the_task_created(self):
        array = self._array(users=["acc1/user2", "acc2/user1", "realm1::acc1/user1"])
        array.attached.add(("acc1/user2", self.READ))
        array.refuse["post_object_store_access_policies_object_store_users"] = REFUSED
        module = _module(policy=[self.READ])
        _run(module, array)
        assert REFUSED in _failure(module)
        assert array.users == ["acc1/user2", "acc2/user1", "realm1::acc1/user1"]
        assert array.attached == set([("acc1/user2", self.READ)])
        array.blade.delete_object_store_users.assert_called_once_with(
            ids=["id-of-acc1/user1"]
        )

    def test_refused_create_is_not_rolled_back(self):
        for message in (REFUSED, USER_EXISTS):
            array = self._array()
            array.refuse["post_object_store_users"] = message
            module = _module(access_key=True, policy=[self.READ])
            _run(module, array)
            assert _failure(module) == (
                "Failed to create account acc1/user1. Error:" + message
            )
            array.blade.delete_object_store_users.assert_not_called()
            array.blade.post_object_store_access_keys.assert_not_called()
            attach = array.blade.post_object_store_access_policies_object_store_users
            attach.assert_not_called()

    @staticmethod
    def _create_answers(array, items):
        """Let the array accept a create and answer it with these items."""
        post_user = array.blade.post_object_store_users.side_effect

        def post(**kwargs):
            post_user(**kwargs)
            return _ok(items)

        array.blade.post_object_store_users.side_effect = post

    def test_create_answer_that_does_not_identify_the_user_is_not_rolled_back(self):
        nameless = Mock(spec=["id"])
        nameless.id = "id-of-acc1/user1"
        without_id = Mock(spec=["name"])
        without_id.name = "acc1/user1"
        answers = (
            [],
            [_user("acc1/user2")],
            [without_id],
            [nameless],
            [_user("acc1/user1"), _user("acc1/user2")],
        )
        for items in answers:
            array = self._array(users=["acc1/user2"])
            self._create_answers(array, items)
            array.refuse["post_object_store_access_policies_object_store_users"] = (
                REFUSED
            )
            module = _module(access_key=True, policy=[self.READ])
            _run(module, array)
            message = _failure(module)
            assert "Failed to add policy pure:policy/object-read" in message
            assert REFUSED in message
            assert "was created and is left on the array" in message
            assert "it was not removed" in message
            assert message.endswith("The access key generated for it was not returned.")
            assert SECRET not in str(module.fail_json.call_args)
            array.blade.delete_object_store_users.assert_not_called()
            assert array.users == ["acc1/user2", "acc1/user1"]

    def test_existing_user_is_never_removed(self):
        for check_mode in (False, True):
            array = self._array(users=["acc1/user1"])
            for method in (
                "post_object_store_access_policies_object_store_users",
                "post_object_store_users",
            ):
                array.refuse[method] = REFUSED
            module = _module(
                check_mode=check_mode, access_key=True, policy=[self.READ, "acc1/pol1"]
            )
            _run(module, array)
            assert _changed(module) is True
            array.blade.delete_object_store_users.assert_not_called()
            assert array.users == ["acc1/user1"]

    def test_check_mode_has_no_rollback(self):
        array = self._array()
        for method in (
            "post_object_store_access_policies_object_store_users",
            "get_object_store_users_object_store_access_policies",
            "delete_object_store_users",
        ):
            array.refuse[method] = REFUSED
        module = _module(check_mode=True, access_key=True, policy=[self.READ])
        _run(module, array)
        assert _changed(module) is True
        assert _facts(module) == {}
        _no_writes(array.blade)
        array.blade.get_object_store_users_object_store_access_policies.assert_not_called()

    def test_second_attach_refused_leaves_no_user_with_half_its_policies(self):
        array = self._array()
        attach = array.blade.post_object_store_access_policies_object_store_users
        accept = attach.side_effect

        def refuse_the_second(**kwargs):
            if attach.call_count > 1:
                return _error(REFUSED)
            return accept(**kwargs)

        attach.side_effect = refuse_the_second
        module = _module(policy=[self.READ, "acc1/pol1"])
        _run(module, array)
        message = _failure(module)
        assert "Failed to add policy acc1/pol1" in message
        assert message.endswith("was created by this task and has been removed again.")
        assert array.users == []
        assert array.attached == set()

    def test_policy_the_array_refuses_without_an_account_reference(self):
        # An answer that does not say which account a policy belongs to
        # leaves the decision to the array; its refusal undoes the create.
        array = _Array(
            accounts=["acc1", "acc2"], policies=["acc2/pol1"], policy_owner=False
        )
        module = _module(policy=["acc2/pol1"])
        _run(module, array)
        message = _failure(module)
        assert POLICY_ACCOUNT in message
        assert message.endswith("was created by this task and has been removed again.")
        assert array.users == []

    def test_failed_removal_after_a_refused_attach_is_reported(self):
        array = self._array()
        array.refuse["post_object_store_access_policies_object_store_users"] = REFUSED
        array.refuse["delete_object_store_users"] = "User is in use."
        module = _module(access_key=True, policy=[self.READ])
        _run(module, array)
        assert _failure(module) == (
            "Failed to add policy pure:policy/object-read to account user "
            "acc1/user1. Error: " + REFUSED + ". Object store user acc1/user1 "
            "was created by this task and could not be removed again, so it is "
            "left on the array without all the policies of the task. The access "
            "key generated for it was not returned. Error of the removal: User "
            "is in use."
        )
        assert SECRET not in str(module.fail_json.call_args)
        assert array.users == ["acc1/user1"]
        array.blade.delete_object_store_users.assert_called_once_with(
            ids=["id-of-acc1/user1"]
        )

    def test_full_access_named_in_another_case_is_kept(self):
        array = _Array(policies=["pure:policy/full-access"])
        post_user = array.blade.post_object_store_users.side_effect

        def post_with_default(**kwargs):
            array.attached.add((kwargs["names"][0], "pure:policy/full-access"))
            return post_user(**kwargs)

        array.blade.post_object_store_users.side_effect = post_with_default
        module = _module(policy=["PURE:POLICY/Full-Access"])
        _run(module, array)
        assert _changed(module) is True
        assert array.attached == set([("acc1/user1", "pure:policy/full-access")])
        detach = array.blade.delete_object_store_access_policies_object_store_users
        detach.assert_not_called()

    def test_fleet_context_is_passed_to_the_policy_calls(self):
        array = self._array()
        array.refuse["post_object_store_access_policies_object_store_users"] = REFUSED
        module = _module(policy=[self.READ], context="fb2")
        _run(module, array)
        assert REFUSED in _failure(module)
        array.blade.get_object_store_access_policies.assert_called_once_with(
            names=[self.READ], context_names=["fb2"]
        )
        array.blade.delete_object_store_users.assert_called_once_with(
            ids=["id-of-acc1/user1"], context_names=["fb2"]
        )

    def test_checked_policies_without_ids(self):
        policy = Mock(spec=["name"])
        policy.name = "pure:policy/object-read"
        blade = Mock()
        blade.get_object_store_access_policies.return_value = _ok([policy])
        module = _module(policy=[self.READ, self.READ.upper(), "pure:policy/x"])
        with patch(MOD + ".LooseVersion", RealLooseVersion):
            wanted = purefb_s3user._checked_policies(
                module, blade, "2.30", Mock(spec=["name"])
            )
        assert wanted == [self.READ, "pure:policy/x"]
        module.fail_json.assert_not_called()


class TestMissingAccount:
    """A removing state without the account is no change; the rest fails."""

    def test_absent_without_the_account_is_unchanged(self):
        for account in ("acc1", "realm1::acc1"):
            for check_mode in (False, True):
                array = _Array(accounts=[])
                module = _module(check_mode=check_mode, account=account, state="absent")
                _run(module, array)
                assert _changed(module) is False
                assert module.exit_json.call_args[1]["msg"] == (
                    "Object Store Account {0} does not exist, so it has no user "
                    "user1.".format(account)
                )
                array.blade.get_object_store_users.assert_not_called()
                _no_writes(array.blade)

    def test_remove_key_without_the_account_is_unchanged(self):
        for account in ("acc1", "realm1::acc1"):
            for check_mode in (False, True):
                array = _Array(accounts=[], keys=[_key(KEY_A, "acc2/user1")])
                module = _module(
                    check_mode=check_mode,
                    account=account,
                    state="remove_key",
                    key_name=KEY_A,
                )
                _run(module, array)
                assert _changed(module) is False
                assert module.exit_json.call_args[1]["msg"] == (
                    "Object Store Account {0} does not exist, so its user user1 "
                    "has no access key to remove.".format(account)
                )
                array.blade.get_object_store_access_keys.assert_not_called()
                _no_writes(array.blade)
                assert sorted(array.keys) == [KEY_A]

    def test_absent_names_the_account_as_the_array_holds_it(self):
        array = _Array(accounts=[])
        module = _module(account="ACC1", state="absent")
        _run(module, array)
        assert _changed(module) is False
        assert module.exit_json.call_args[1]["msg"].startswith(
            "Object Store Account acc1 does not exist"
        )

    def test_answer_without_an_account_is_not_a_missing_account(self):
        # Only the array's "does not exist" says that there is no account.
        for state in ("absent", "remove_key", "present", "keystate"):
            for check_mode in (False, True):
                array = _Array(users=["acc1/user1"])
                array.blade.get_object_store_accounts.side_effect = lambda **kw: _ok()
                module = _module(check_mode=check_mode, state=state, key_name=KEY_A)
                _run(module, array)
                assert _failure(module) == (
                    "Failed to read object store account acc1. Error: the array "
                    "answered without the account."
                )
                _no_writes(array.blade)

    def test_account_in_a_realm_that_is_not_shown_fails(self):
        for account, realm in (("hid::acc1", "hid"), ("HID::acc1", "hid")):
            for state in ("absent", "remove_key"):
                for check_mode in (False, True):
                    array = _Array(accounts=[], hidden=["hid"])
                    module = _module(
                        check_mode=check_mode,
                        account=account,
                        state=state,
                        key_name=KEY_A,
                    )
                    _run(module, array)
                    assert _failure(module) == (
                        "Object Store Account {0}::acc1 cannot be looked up: realm "
                        "{0} is not shown to the identity of this task.".format(realm)
                    )
                    array.blade.get_realms.assert_called_once_with(names=[realm])
                    array.blade.get_object_store_users.assert_not_called()
                    _no_writes(array.blade)

    def test_account_in_a_realm_that_does_not_exist_is_unchanged(self):
        for state in ("absent", "remove_key"):
            for check_mode in (False, True):
                array = _Array(accounts=[], hidden=["hid"])
                module = _module(
                    check_mode=check_mode,
                    account="nope::acc1",
                    state=state,
                    key_name=KEY_A,
                )
                _run(module, array)
                assert _changed(module) is False
                assert module.exit_json.call_args[1]["msg"].startswith(
                    "Object Store Account nope::acc1 does not exist, so "
                )
                array.blade.get_realms.assert_called_once_with(names=["nope"])
                _no_writes(array.blade)

    def test_realm_is_read_only_for_a_removing_state_without_the_account(self):
        # an account that names no realm has no realm to read
        array = _Array(accounts=[])
        module = _module(state="absent")
        _run(module, array)
        assert _changed(module) is False
        array.blade.get_realms.assert_not_called()
        # the account exists: the user decides, the realm is not read
        for state in ("absent", "remove_key"):
            array = _Array(accounts=["realm1::acc1"], hidden=["realm1"], realms=[])
            module = _module(account="realm1::acc1", state=state, key_name=KEY_A)
            _run(module, array)
            assert _changed(module) is False
            array.blade.get_realms.assert_not_called()
        # the other states fail as before, without the read
        for state in ("present", "keystate"):
            array = _Array(accounts=[], hidden=["hid"])
            module = _module(account="hid::acc1", state=state, key_name=KEY_A)
            _run(module, array)
            assert _failure(module) == "Object Store Account hid::acc1 does not exist"
            array.blade.get_realms.assert_not_called()

    def test_realm_read_and_the_rest_version(self):
        # no realms below REST 2.19; the realm read takes a context from 2.24
        cases = (
            ("2.18", "", None),
            ("2.19", "", dict(names=["hid"])),
            ("2.23", "fb2", None),
            ("2.24", "fb2", dict(names=["hid"], context_names=["fb2"])),
        )
        for api_version, context, read in cases:
            array = _Array(accounts=[], hidden=["hid"])
            module = _module(account="hid::acc1", state="absent", context=context)
            _run(module, array, api_version=api_version)
            if read is None:
                assert _changed(module) is False
                array.blade.get_realms.assert_not_called()
            else:
                assert "is not shown to the identity" in _failure(module)
                array.blade.get_realms.assert_called_once_with(**read)

    def test_other_states_fail_without_the_account(self):
        cases = (
            dict(state="present"),
            dict(state="present", access_key=True),
            dict(state="present", policy=["pure:policy/object-read"]),
            dict(state="keystate", key_name=KEY_A, enable_key=False),
        )
        for overrides in cases:
            for check_mode in (False, True):
                array = _Array(accounts=[], policies=["pure:policy/object-read"])
                module = _module(check_mode=check_mode, **overrides)
                _run(module, array)
                assert _failure(module) == "Object Store Account acc1 does not exist"
                _no_writes(array.blade)

    def test_missing_user_of_an_existing_account_has_no_message(self):
        for state in ("absent", "remove_key"):
            array = _Array()
            module = _module(state=state, key_name=KEY_A)
            _run(module, array)
            assert _changed(module) is False
            assert "msg" not in module.exit_json.call_args[1]
            _no_writes(array.blade)


class TestKeyFacts:
    """s3user_info carries the key name and the access key ID."""

    def test_generated_key_of_a_realm_user(self):
        array = _Array(accounts=["realm1::acc1"])
        module = _module(account="realm1::acc1", access_key=True)
        _run(module, array)
        facts = _facts(module)["fb_s3user"]
        assert facts["user"] == "realm1::acc1/user1"
        assert facts["access_id"] == "realm1::PSFBIGENERATED0001"
        assert facts["access_key_id"] == "PSFBIGENERATED0001"
        assert facts["access_key"] == SECRET

    def test_generated_key_of_an_array_level_user(self):
        array = _Array()
        module = _module(access_key=True)
        _run(module, array)
        facts = _facts(module)["fb_s3user"]
        assert facts["access_id"] == "PSFBIGENERATED0001"
        assert facts["access_key_id"] == "PSFBIGENERATED0001"

    def test_second_key_of_an_existing_realm_user(self):
        array = _Array(
            accounts=["realm1::acc1"],
            users=["realm1::acc1/user1"],
            keys=[_key("realm1::" + KEY_A, "realm1::acc1/user1")],
        )
        module = _module(account="realm1::acc1", access_key=True, multiple_keys=True)
        _run(module, array)
        facts = _facts(module)["fb_s3user"]
        assert facts["access_id"] == "realm1::PSFBIGENERATED0001"
        assert facts["access_key_id"] == "PSFBIGENERATED0001"

    def test_access_key_id_falls_back_to_the_name(self):
        key = _key("PSFBIGENERATED0009", "acc1/user1", secret=SECRET)
        key.access_key_id = None
        module = _module()
        facts = purefb_s3user._key_facts(module, "acc1/user1", key)
        assert facts == {
            "user": "acc1/user1",
            "enabled": True,
            "access_key": SECRET,
            "access_id": "PSFBIGENERATED0009",
            "access_key_id": "PSFBIGENERATED0009",
        }

    def test_returned_id_is_accepted_as_key_name(self):
        array = _Array(accounts=["realm1::acc1"])
        module = _module(account="realm1::acc1", access_key=True)
        _run(module, array)
        facts = _facts(module)["fb_s3user"]
        for key_name in (facts["access_key_id"], facts["access_id"]):
            module = _module(
                account="realm1::acc1",
                state="keystate",
                key_name=key_name,
                enable_key=False,
            )
            _run(module, array)
            module.fail_json.assert_not_called()
        assert array.enabled(facts["access_id"]) is False


class TestCheckedReads:
    """A read that is refused is reported, never taken for a missing object."""

    def test_refused_account_read(self):
        array = _Array(users=["acc1/user1"])
        array.refuse["get_object_store_accounts"] = REFUSED
        module = _module()
        _run(module, array)
        message = _failure(module)
        assert REFUSED in message
        assert "does not exist" not in message

    def test_refused_user_read_is_not_a_create(self):
        array = _Array(users=["acc1/user1"])
        array.refuse["get_object_store_users"] = REFUSED
        module = _module(access_key=True)
        _run(module, array)
        assert REFUSED in _failure(module)
        _no_writes(array.blade)

    def test_refused_user_read_is_not_absent(self):
        array = _Array(users=["acc1/user1"])
        array.refuse["get_object_store_users"] = REFUSED
        module = _module(state="absent")
        _run(module, array)
        assert REFUSED in _failure(module)
        _no_writes(array.blade)

    def test_refused_key_read_in_remove_key(self):
        array = _Array(users=["acc1/user1"], keys=[_key(KEY_A, "acc1/user1")])
        array.refuse["get_object_store_access_keys"] = REFUSED
        module = _module(state="remove_key", key_name=KEY_A)
        _run(module, array)
        assert REFUSED in _failure(module)
        _no_writes(array.blade)

    def test_refused_key_read_in_keystate(self):
        array = _Array(users=["acc1/user1"], keys=[_key(KEY_A, "acc1/user1")])
        array.refuse["get_object_store_access_keys"] = REFUSED
        module = _module(state="keystate", key_name=KEY_A, enable_key=False)
        _run(module, array)
        message = _failure(module)
        assert REFUSED in message
        assert "does not exist" not in message

    def test_refused_key_list(self):
        array = _Array(users=["acc1/user1"])
        array.refuse["get_object_store_access_keys"] = REFUSED
        module = _module(access_key=True)
        _run(module, array)
        message = _failure(module)
        assert "Failed to list access keys" in message
        assert REFUSED in message
        _no_writes(array.blade)

    def test_refused_import_lookup(self):
        for users in (["acc1/user1"], []):
            array = _Array(users=users)
            array.refuse["get_object_store_access_keys"] = REFUSED
            module = _module(imported_key=KEY_A, imported_secret=SECRET)
            _run(module, array)
            assert REFUSED in _failure(module)
            _no_writes(array.blade)

    def test_refused_policy_membership_read(self):
        array = _Array(policies=["pure:policy/object-read"])
        array.refuse["get_object_store_users_object_store_access_policies"] = REFUSED
        module = _module(policy=["pure:policy/object-read"])
        _run(module, array)
        message = _failure(module)
        assert "Failed to read the access policies" in message
        assert REFUSED in message
        assert message.endswith("was created by this task and has been removed again.")
        assert array.attached == set()
        assert array.users == []
        array.blade.delete_object_store_users.assert_called_once_with(
            ids=["id-of-acc1/user1"]
        )

    def test_refused_policy_membership_read_of_an_existing_user(self):
        for check_mode in (False, True):
            array = _Array(users=["acc1/user1"], policies=["pure:policy/object-read"])
            array.refuse["get_object_store_users_object_store_access_policies"] = (
                REFUSED
            )
            module = _module(check_mode=check_mode, policy=["pure:policy/object-read"])
            _run(module, array)
            assert _failure(module) == (
                "Failed to read the access policies of object store user "
                "acc1/user1. Error: " + REFUSED
            )
            array.blade.get_object_store_access_policies.assert_not_called()
            _no_writes(array.blade)
            assert array.users == ["acc1/user1"]

    def test_refused_realm_read_is_not_a_missing_account(self):
        for state in ("absent", "remove_key"):
            for check_mode in (False, True):
                array = _Array(accounts=[])
                array.refuse["get_realms"] = REFUSED
                module = _module(
                    check_mode=check_mode,
                    account="realm1::acc1",
                    state=state,
                    key_name=KEY_A,
                )
                _run(module, array)
                assert _failure(module) == (
                    "Failed to read realm realm1. Error: " + REFUSED
                )
                _no_writes(array.blade)

    def test_refused_policy_read(self):
        for users in ([], ["acc1/user1"]):
            for check_mode in (False, True):
                array = _Array(users=users, policies=["pure:policy/object-read"])
                array.refuse["get_object_store_access_policies"] = REFUSED
                module = _module(
                    check_mode=check_mode, policy=["pure:policy/object-read"]
                )
                _run(module, array)
                assert _failure(module) == (
                    "Failed to read access policy pure:policy/object-read. "
                    "Error: " + REFUSED
                )
                assert _warnings(module) == []
                _no_writes(array.blade)

    def test_refused_account_read_is_not_a_missing_account(self):
        for state in ("absent", "remove_key"):
            array = _Array(users=["acc1/user1"], keys=[_key(KEY_A, "acc1/user1")])
            array.refuse["get_object_store_accounts"] = REFUSED
            module = _module(state=state, key_name=KEY_A)
            _run(module, array)
            message = _failure(module)
            assert REFUSED in message
            assert "does not exist" not in message
            _no_writes(array.blade)


class TestHelpers:
    """The private helpers."""

    def test_realm_of(self):
        assert purefb_s3user._realm_of("acc1") == ""
        assert purefb_s3user._realm_of("realm1::acc1") == "realm1"
        assert purefb_s3user._realm_of("") == ""
        assert purefb_s3user._realm_of(None) == ""

    def test_same_name(self):
        assert purefb_s3user._same_name("REALM1::Acc1/User1", "realm1::acc1/user1")
        assert not purefb_s3user._same_name("acc1/user1", "acc1/user2")
        assert not purefb_s3user._same_name(None, "acc1/user1")
        assert purefb_s3user._same_name(None, "")

    def test_owner(self):
        assert purefb_s3user._owner(_key(KEY_A, "acc1/user1")) == "acc1/user1"
        orphan = Mock(spec=["name"])
        assert purefb_s3user._owner(orphan) is None

    def test_one_name(self):
        module = _module(account="realm1::acc1", key_name="realm1::" + KEY_A)
        for option in ("name", "account", "key_name"):
            purefb_s3user._one_name(module, option)
        module.fail_json.assert_not_called()
        cases = (
            (None, "name must not be empty."),
            ("", "name must not be empty."),
            (" ", "name must not be empty."),
            ("a,b", "name names more than one object (a,b)."),
            ("a*", "name names more than one object (a*)."),
        )
        for value, message in cases:
            module = _module(name=value)
            try:
                purefb_s3user._one_name(module, "name")
            except SystemExit:
                pass
            assert _failure(module).startswith(message)

    def test_qualify_key(self):
        module = _module(account="realm1::acc1", key_name=KEY_A)
        purefb_s3user._qualify_key(module, "key_name")
        assert module.params["key_name"] == "realm1::" + KEY_A
        module = _module(account="acc1", key_name=KEY_A)
        purefb_s3user._qualify_key(module, "key_name")
        assert module.params["key_name"] == KEY_A
        module = _module(account="realm1::acc1", imported_key="Realm1::" + KEY_A)
        purefb_s3user._qualify_key(module, "imported_key")
        assert module.params["imported_key"] == "realm1::" + KEY_A
        module.fail_json.assert_not_called()

    @patch(MOD + ".LooseVersion", RealLooseVersion)
    def test_context_kwargs(self):
        module = _module(context="fb2")
        assert purefb_s3user._context_kwargs(module, "2.17") == {
            "context_names": ["fb2"]
        }
        assert purefb_s3user._context_kwargs(module, "2.16") == {}
        assert purefb_s3user._context_kwargs(_module(), "2.30") == {}

    @patch(MOD + ".get_error_message", side_effect=_error_message)
    def test_checked_item(self, mock_error):
        module = _module()
        item = _named("acc1")
        assert purefb_s3user._checked_item(module, _ok([item]), "x") is item
        assert purefb_s3user._checked_item(module, _ok([]), "x") is None
        assert purefb_s3user._checked_item(module, _error(NO_KEY), "x") is None
        module.fail_json.assert_not_called()
        try:
            purefb_s3user._checked_item(module, _error(REFUSED, 403), "access key k")
        except SystemExit:
            pass
        assert _failure(module) == "Failed to read access key k. Error: " + REFUSED


def _run_task(module, array, api_version="2.30"):
    """Run main() against the stand-in array.

    Returns the stand-ins of AnsibleModule and of get_system: the second
    tells whether the array was contacted at all.
    """
    with patch(MOD + ".AnsibleModule", return_value=module) as ansible_module, patch(
        MOD + ".get_system", return_value=array.blade
    ) as get_system, patch(
        MOD + ".get_rest_api_version", return_value=api_version
    ), patch(
        MOD + ".LooseVersion", RealLooseVersion
    ), patch(
        MOD + ".HAS_PYPURECLIENT", True
    ), patch(
        MOD + ".ObjectStoreAccessKey", side_effect=lambda **kw: kw
    ), patch(
        MOD + ".ObjectStoreAccessKeyPost", side_effect=lambda **kw: kw
    ), patch(
        MOD + ".get_error_message", side_effect=_error_message
    ):
        try:
            main()
        except SystemExit:
            pass
    return ansible_module, get_system


def _scopes():
    """Two users with a key each, outside any realm and in realm1."""
    return _Array(
        accounts=["acc1", "acc2", "realm1::acc1"],
        users=["acc1/user1", "acc1/user2", "realm1::acc1/user1"],
        keys=[
            _key(KEY_A, "acc1/user1"),
            _key(KEY_B, "acc1/user2"),
            _key("realm1::" + KEY_A, "realm1::acc1/user1"),
        ],
        realms=("realm1",),
    )


def _untouched(array):
    assert array.users == ["acc1/user1", "acc1/user2", "realm1::acc1/user1"]
    assert sorted(array.keys) == [KEY_A, KEY_B, "realm1::" + KEY_A]


def _not_there(check_mode=False, **overrides):
    """Run a removing task that names what cannot be there.

    Returns the one warning of the task, after checking that the task
    reported no change, that the array was not contacted and that the
    warning shows no access key.
    """
    array = _scopes()
    module = _module(check_mode=check_mode, **overrides)
    ansible_module, get_system = _run_task(module, array)
    module.fail_json.assert_not_called()
    module.exit_json.assert_called_once_with(changed=False)
    get_system.assert_not_called()
    assert array.blade.mock_calls == []
    _untouched(array)
    warnings = _warnings(module)
    assert len(warnings) == 1
    assert "PSFBI" not in warnings[0]
    assert warnings[0].endswith(" Nothing was removed.")
    return warnings[0]


class TestRemovingTasks:
    """state=absent and state=remove_key report no change for what is not
    there or cannot be there, and remove only what the task names"""

    def test_module_runs_with_the_name_helpers_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        for helper in ("absent_unless_one_object_name", "one_object_name"):
            assert getattr(sys.modules[MOD], helper) is getattr(real_common, helper)

    def test_name_parts(self):
        parts = purefb_s3user._name_parts
        assert parts(_module()) == {"name": "user1", "account": "acc1"}
        assert parts(_module(account="realm1::acc1")) == {
            "name": "user1",
            "realm in account": "realm1",
            "account": "acc1",
        }
        assert parts(_module(account="realm1::", name="")) == {
            "name": "",
            "realm in account": "realm1",
            "account": "",
        }

    # ---------------- name and account ----------------

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("state", ["absent", "remove_key"])
    @pytest.mark.parametrize(
        "option,value,label,shown,reason",
        [
            ("name", "user1,user2", "name", "'user1,user2'", LIST_OR_PATTERN),
            ("name", "user1,acc1/user2", "name", "'user1,acc1/user2'", LIST_OR_PATTERN),
            ("name", "user1,", "name", "'user1,'", LIST_OR_PATTERN),
            ("name", ",user1", "name", "',user1'", LIST_OR_PATTERN),
            ("name", "user*", "name", "'user*'", LIST_OR_PATTERN),
            ("name", "user1*", "name", "'user1*'", LIST_OR_PATTERN),
            ("name", "*", "name", "'*'", LIST_OR_PATTERN),
            ("name", "", "name", "''", EMPTY),
            ("name", "  ", "name", "'  '", EMPTY),
            ("name", "user1\nuser2", "name", "'user1\\nuser2'", CONTROL_CHARACTER),
            ("account", "acc1,acc2", "account", "'acc1,acc2'", LIST_OR_PATTERN),
            ("account", "acc1,", "account", "'acc1,'", LIST_OR_PATTERN),
            ("account", "acc*", "account", "'acc*'", LIST_OR_PATTERN),
            ("account", "", "account", "''", EMPTY),
            ("account", "  ", "account", "'  '", EMPTY),
            ("account", "realm1::", "account", "''", EMPTY),
            ("account", "::acc1", "realm in account", "''", EMPTY),
            ("account", "realm1::acc*", "account", "'acc*'", LIST_OR_PATTERN),
            (
                "account",
                "realm*::acc1",
                "realm in account",
                "'realm*'",
                LIST_OR_PATTERN,
            ),
        ],
    )
    def test_name_of_no_object_ends_the_removal_unchanged(
        self, option, value, label, shown, reason, state, check_mode
    ):
        overrides = {"state": state, "key_name": KEY_A, option: value}
        warning = _not_there(check_mode=check_mode, **overrides)

        assert warning == (
            "{0} {1} is not the name of one object: {2}. Nothing was "
            "removed.".format(label, shown, reason)
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "overrides,told",
        [
            (dict(state="present", name="user1,user*"), "name names more than one"),
            (dict(state="present", account=""), "account must not be empty."),
            (
                dict(state="keystate", name="user*", key_name=KEY_A),
                "name names more than one",
            ),
            (
                dict(state="keystate", account="acc1,acc2", key_name=KEY_A),
                "account names more than one",
            ),
            (dict(state="keystate", key_name=""), "key_name must not be empty."),
            (
                dict(state="keystate", key_name="PSFBI*"),
                "key_name names more than one",
            ),
            (
                dict(state="keystate", key_name="realm1::" + KEY_A),
                "cannot belong to object store user acc1/user1",
            ),
        ],
    )
    def test_only_a_removing_task_is_settled_by_its_names(
        self, overrides, told, check_mode
    ):
        array = _scopes()
        module = _module(check_mode=check_mode, **overrides)
        _run_task(module, array)

        assert told in _failure(module)
        module.warn.assert_not_called()
        _no_writes(array.blade)
        _untouched(array)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "overrides",
        [
            dict(state="absent", name="user9"),
            dict(state="absent", account="realm1::acc1", name="user9"),
            dict(state="remove_key", name="user9", key_name=KEY_A),
            dict(state="remove_key", key_name=KEY_NONE),
            dict(state="remove_key", account="realm1::acc1", key_name=KEY_NONE),
        ],
    )
    def test_what_is_missing_is_unchanged_without_a_warning(
        self, overrides, check_mode
    ):
        array = _scopes()
        module = _module(check_mode=check_mode, **overrides)
        _run_task(module, array)

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_not_called()
        _no_writes(array.blade)
        _untouched(array)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "account,name",
        [
            ("acc1", "USER1"),
            ("acc1", " user1 "),
            (" acc1 ", "user1"),
            (" acc1\n", "\tUser1 "),
        ],
    )
    def test_user_is_removed_under_the_name_the_array_returned(
        self, account, name, check_mode
    ):
        """The array finds a user in another letter case and refuses to
        delete it under that spelling"""
        array = _scopes()
        module = _module(
            check_mode=check_mode, state="absent", account=account, name=name
        )
        _run_task(module, array)

        assert _changed(module) is True
        module.warn.assert_not_called()
        array.blade.get_object_store_users.assert_called_once_with(
            names=["acc1/" + name.strip()]
        )
        if check_mode:
            _no_writes(array.blade)
            _untouched(array)
        else:
            array.blade.delete_object_store_users.assert_called_once_with(
                names=["acc1/user1"]
            )
            assert array.users == ["acc1/user2", "realm1::acc1/user1"]

    def test_realm_user_is_removed_under_its_stored_name(self):
        array = _scopes()
        module = _module(state="absent", account="realm1::ACC1 ", name="User1")
        _run_task(module, array)

        assert _changed(module) is True
        array.blade.delete_object_store_users.assert_called_once_with(
            names=["realm1::acc1/user1"]
        )
        assert array.users == ["acc1/user1", "acc1/user2"]

    def test_rollback_of_a_new_user_still_names_the_user_of_the_task(self):
        """A user this task has just created is removed as the task names it"""
        array = _Array()
        array.refuse["post_object_store_access_keys"] = REFUSED
        module = _module(name="User9", access_key=True)
        _run_task(module, array)

        assert "creation failed" in _failure(module)
        array.blade.delete_object_store_users.assert_called_once_with(
            names=["acc1/User9"]
        )

    # ---------------- key_name ----------------

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("account", ["acc1", "realm1::acc1"])
    @pytest.mark.parametrize(
        "key_name,reason",
        [
            ("", EMPTY),
            ("  ", EMPTY),
            (KEY_A + "," + KEY_B, LIST_OR_PATTERN),
            (KEY_A + ",", LIST_OR_PATTERN),
            ("," + KEY_A, LIST_OR_PATTERN),
            ("PSFBI*", LIST_OR_PATTERN),
            ("*", LIST_OR_PATTERN),
            ("realm1::PSFBI*", LIST_OR_PATTERN),
            (KEY_A + "\n" + KEY_B, CONTROL_CHARACTER),
            ("realm1::", "it holds no access key ID"),
            ("realm1::  ", "it holds no access key ID"),
            ("::" + KEY_A, "its realm prefix is empty"),
        ],
    )
    def test_key_name_of_no_key_ends_the_removal_unchanged(
        self, key_name, reason, account, check_mode
    ):
        warning = _not_there(
            check_mode=check_mode,
            state="remove_key",
            account=account,
            key_name=key_name,
        )

        assert warning == (
            "key_name is not the name of one access key: {0}. Nothing was "
            "removed.".format(reason)
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "account,key_name,scope",
        [
            (
                "acc1",
                "realm1::" + KEY_A,
                "the user is not in a realm and its access keys are named "
                "without a realm prefix",
            ),
            (
                "realm1::acc1",
                "realm2::" + KEY_A,
                "the user is in realm realm1 and its access keys are named "
                "realm1::<access key ID>",
            ),
        ],
    )
    def test_key_name_of_another_scope_ends_the_removal_unchanged(
        self, account, key_name, scope, check_mode
    ):
        """A user holds only access keys of its own realm"""
        warning = _not_there(
            check_mode=check_mode,
            state="remove_key",
            account=account,
            key_name=key_name,
        )

        assert warning == (
            "key_name is not the name of an access key of object store user "
            "{0}/user1: {1}. Nothing was removed.".format(account, scope)
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "account,key_name,stored",
        [
            ("acc1", " " + KEY_A + " ", KEY_A),
            ("acc1", KEY_A.lower(), KEY_A),
            ("realm1::acc1", KEY_A + "\n", "realm1::" + KEY_A),
            ("realm1::acc1", " REALM1::" + KEY_A + " ", "realm1::" + KEY_A),
            (" Realm1::ACC1 ", "realm1 :: " + KEY_A, "realm1::" + KEY_A),
        ],
    )
    def test_key_is_removed_under_the_name_the_array_returned(
        self, account, key_name, stored, check_mode
    ):
        array = _scopes()
        module = _module(
            check_mode=check_mode,
            state="remove_key",
            account=account,
            key_name=key_name,
        )
        _run_task(module, array)

        assert _changed(module) is True
        assert [w for w in _warnings(module) if "lowercase" not in w] == []
        if check_mode:
            _no_writes(array.blade)
            _untouched(array)
        else:
            array.blade.delete_object_store_access_keys.assert_called_once_with(
                names=[stored]
            )
            assert stored not in array.keys
            assert len(array.keys) == 2

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_key_of_another_user_is_left_with_a_warning_without_the_key(
        self, check_mode
    ):
        array = _scopes()
        module = _module(check_mode=check_mode, state="remove_key", key_name=KEY_B)
        _run_task(module, array)

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        warnings = _warnings(module)
        assert len(warnings) == 1
        assert "PSFBI" not in warnings[0]
        assert "acc1/user2, not to acc1/user1" in warnings[0]
        _no_writes(array.blade)
        _untouched(array)

    # ---------------- imported_key and imported_secret ----------------

    def test_the_pair_is_no_longer_checked_for_every_state(self):
        array = _scopes()
        ansible_module, get_system = _run_task(_module(), array)

        assert "required_together" not in ansible_module.call_args[1]
        assert ansible_module.call_args[1]["required_if"] == [
            ["state", "remove_key", ["key_name"]],
            ["state", "keystate", ["key_name"]],
        ]

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "pair",
        [dict(imported_key=KEY_NONE), dict(imported_secret=SECRET)],
    )
    @pytest.mark.parametrize("state", ["present", "keystate"])
    def test_half_a_pair_fails_a_task_that_does_not_remove(
        self, state, pair, check_mode
    ):
        array = _scopes()
        module = _module(check_mode=check_mode, state=state, key_name=KEY_A, **pair)
        ansible_module, get_system = _run_task(module, array)

        assert _failure(module) == (
            "parameters are required together: imported_key, imported_secret"
        )
        get_system.assert_not_called()
        assert array.blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "pair",
        [dict(imported_key=KEY_NONE), dict(imported_secret=SECRET)],
    )
    def test_half_a_pair_is_not_looked_at_by_a_removal(self, pair, check_mode):
        for overrides, changed in (
            (dict(state="absent"), True),
            (dict(state="absent", name="user9"), False),
            (dict(state="remove_key", key_name=KEY_A), True),
            (dict(state="remove_key", key_name=KEY_NONE), False),
        ):
            array = _scopes()
            overrides.update(pair)
            module = _module(check_mode=check_mode, **overrides)
            _run_task(module, array)

            assert _changed(module) is changed
            module.warn.assert_not_called()

    def test_a_whole_pair_and_no_pair_pass(self):
        for pair in (dict(), dict(imported_key=KEY_NONE, imported_secret=SECRET)):
            module = _module(**pair)
            purefb_s3user._check_imported_pair(module)
            module.fail_json.assert_not_called()

    # ---------------- context ----------------

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("state", ["absent", "remove_key", "present", "keystate"])
    def test_context_that_is_not_in_the_fleet_fails_as_that(self, state, check_mode):
        array = _scopes()
        array.refuse["get_object_store_accounts"] = NOT_IN_FLEET
        module = _module(
            check_mode=check_mode, state=state, key_name=KEY_A, context="array9"
        )
        _run_task(module, array)

        assert _failure(module) == (
            "Array array9 named in context is not in the fleet. Error: "
            "Cannot find array in fleet"
        )
        array.blade.get_object_store_accounts.assert_called_once_with(
            names=["acc1"], context_names=["array9"]
        )
        _no_writes(array.blade)
        _untouched(array)

    def test_another_refusal_with_a_context_keeps_its_message(self):
        array = _scopes()
        array.refuse["get_object_store_accounts"] = REFUSED
        module = _module(state="absent", context="array2")
        _run_task(module, array)

        assert _failure(module) == (
            "Failed to read object store account acc1. Error: " + REFUSED
        )

    def test_fleet_message_without_a_context_keeps_the_read_message(self):
        """Below REST 2.17 no context is sent, so none is outside the fleet"""
        array = _scopes()
        array.refuse["get_object_store_users"] = NOT_IN_FLEET
        module = _module(state="absent")
        _run_task(module, array, api_version="2.16")

        assert _failure(module) == (
            "Failed to read object store user acc1/user1. Error: " + NOT_IN_FLEET
        )

    def test_names_of_no_object_are_settled_before_the_context(self):
        warning = _not_there(state="absent", name="user*", context="array9")

        assert warning.startswith("name 'user*' is not the name of one object")

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("state", ["absent", "remove_key"])
    def test_removal_with_a_context_sends_it_with_every_request(
        self, state, check_mode
    ):
        array = _scopes()
        module = _module(
            check_mode=check_mode, state=state, key_name=KEY_A, context="array2"
        )
        _run_task(module, array)

        assert _changed(module) is True
        assert array.blade.mock_calls
        for request in array.blade.mock_calls:
            assert request[2]["context_names"] == ["array2"]

    @pytest.mark.parametrize("state", ["absent", "remove_key"])
    def test_removal_without_a_context_sends_none(self, state):
        array = _scopes()
        module = _module(state=state, key_name=KEY_A)
        _run_task(module, array)

        assert _changed(module) is True
        for request in array.blade.mock_calls:
            assert "context_names" not in request[2]


FULL = "pure:policy/full-access"


class _ArrayIgnoringBlanks(_Array):
    """The array of _Array, which also ignores the blanks around a name.

    The array does so in a read by name and in the requests that attach a
    policy to a user and look an attachment up.
    """

    @staticmethod
    def _find(names, wanted):
        return _Array._find(names, wanted.strip())

    def _attachment(self, kwargs):
        named = dict(
            member_names=[kwargs["member_names"][0].strip()],
            policy_names=[kwargs["policy_names"][0].strip()],
        )
        return _Array._attachment(self, named)


class _ArrayWithDefaultPolicy(_ArrayIgnoringBlanks):
    """An array of a release that gives a new user the full-access policy."""

    def _post_object_store_users(self, **kwargs):
        res = _Array._post_object_store_users(self, **kwargs)
        if res.status_code == 200:
            self.attached.add((kwargs["names"][0], FULL))
        return res


class TestPolicyEntriesWithBlanks:
    """An entry of policy given with blanks around it is the policy it names."""

    READ = "pure:policy/object-read"
    ATTACH = "post_object_store_access_policies_object_store_users"
    DETACH = "delete_object_store_access_policies_object_store_users"

    def _array(self, users=(), kind=_ArrayIgnoringBlanks):
        return kind(
            accounts=["acc1"], users=users, policies=[FULL, self.READ, "acc1/pol1"]
        )

    @pytest.mark.parametrize(
        "entry",
        [
            " pure:policy/full-access ",
            "pure:policy/full-access ",
            "\tPURE:policy/Full-Access\n",
        ],
    )
    def test_new_user_keeps_the_full_access_policy_the_task_lists(self, entry):
        array = self._array()
        module = _module(policy=[entry])
        _run(module, array)

        assert _changed(module) is True
        assert array.attached == set([("acc1/user1", FULL)])
        getattr(array.blade, self.DETACH).assert_not_called()
        getattr(array.blade, self.ATTACH).assert_called_once_with(
            member_names=["acc1/user1"], policy_names=[entry.strip()]
        )

    @pytest.mark.parametrize("entry", [" pure:policy/full-access ", FULL])
    def test_policy_the_array_gave_the_new_user_is_kept_when_the_task_lists_it(
        self, entry
    ):
        array = self._array(kind=_ArrayWithDefaultPolicy)
        module = _module(policy=[entry, " acc1/pol1 "])
        _run(module, array)

        assert _changed(module) is True
        assert array.attached == set(
            [("acc1/user1", FULL), ("acc1/user1", "acc1/pol1")]
        )
        getattr(array.blade, self.DETACH).assert_not_called()

    @pytest.mark.parametrize(
        "entry", [" pure:policy/object-read ", "pure:policy/object-read"]
    )
    def test_policy_the_array_gave_the_new_user_is_dropped_when_it_is_not_listed(
        self, entry
    ):
        """Unchanged: a task that lists its policies leaves the user with them"""
        array = self._array(kind=_ArrayWithDefaultPolicy)
        module = _module(policy=[entry])
        _run(module, array)

        assert _changed(module) is True
        assert array.attached == set([("acc1/user1", self.READ)])
        getattr(array.blade, self.ATTACH).assert_called_once_with(
            member_names=["acc1/user1"], policy_names=[self.READ]
        )
        getattr(array.blade, self.DETACH).assert_called_once_with(
            member_names=["acc1/user1"], policy_names=[FULL]
        )

    @pytest.mark.parametrize("entry", [" pure:policy/full-access ", FULL])
    def test_check_mode_reports_the_change_and_writes_nothing(self, entry):
        array = self._array()
        module = _module(check_mode=True, policy=[entry])
        _run(module, array)

        assert _changed(module) is True
        _no_writes(array.blade)
        array.blade.get_object_store_access_policies.assert_called_once_with(
            names=[FULL]
        )

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_entry_an_existing_user_holds_is_not_read_again(self, check_mode):
        array = self._array(users=["acc1/user1"])
        array.attached = set([("acc1/user1", FULL)])
        module = _module(check_mode=check_mode, policy=[" pure:policy/full-access "])
        _run(module, array)

        assert _changed(module) is False
        array.blade.get_object_store_access_policies.assert_not_called()
        _no_writes(array.blade)
        assert array.attached == set([("acc1/user1", FULL)])

    def test_same_policy_with_and_without_blanks_is_attached_once(self):
        array = self._array()
        module = _module(policy=[" acc1/pol1 ", "acc1/pol1"])
        _run(module, array)

        assert _changed(module) is True
        assert array.attached == set([("acc1/user1", "acc1/pol1")])
        getattr(array.blade, self.ATTACH).assert_called_once_with(
            member_names=["acc1/user1"], policy_names=["acc1/pol1"]
        )

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "entry,message",
        [
            ("  ", "policy must not hold an empty entry."),
            (
                " acc1/pol1,pure:policy/object-read ",
                "policy entry  acc1/pol1,pure:policy/object-read  names more than "
                "one object.",
            ),
            (" pure:policy/* ", "policy entry  pure:policy/*  names more than one"),
        ],
    )
    def test_refused_entry_is_shown_as_given(self, entry, message, check_mode):
        """Unchanged: such an entry fails before the array is contacted"""
        array = self._array()
        module = _module(check_mode=check_mode, policy=[self.READ, entry])
        ansible_module, get_system = _run_task(module, array)

        assert message in _failure(module)
        get_system.assert_not_called()
        assert array.blade.mock_calls == []

    @pytest.mark.parametrize("state", ["absent", "remove_key", "keystate"])
    def test_other_states_do_not_look_at_policy(self, state):
        array = self._array(users=["acc1/user1"])
        array.keys[KEY_A] = _key(KEY_A, "acc1/user1")
        module = _module(state=state, key_name=KEY_A, policy=[" acc1/pol1 ", " , "])
        _run(module, array)

        assert _changed(module) is (state != "keystate")
        assert module.params["policy"] == [" acc1/pol1 ", " , "]
        array.blade.get_object_store_access_policies.assert_not_called()


NO_FLEET = (
    "Array {0} named in context is not in the fleet. Error: Purity//FB on "
    "array array1 (REST API version {1}) has no fleets, which start with "
    "REST API version 2.17."
)
# a task and whether it changes the array of _scopes()
CONTEXT_TASKS = [
    (dict(state="present", name="user9"), True),
    (dict(state="present", name="user9", access_key=True, enable_key=False), True),
    (dict(state="present", access_key=True, multiple_keys=True), True),
    (dict(state="present"), False),
    (dict(state="keystate", key_name=KEY_A, enable_key=False), True),
    (dict(state="keystate", key_name=KEY_A), False),
    (dict(state="absent"), True),
    (dict(state="absent", name="user9"), False),
    (dict(state="remove_key", key_name=KEY_A), True),
    (dict(state="remove_key", key_name=KEY_NONE), False),
]
USER_WRITES = (
    "post_object_store_users",
    "delete_object_store_users",
    "post_object_store_access_keys",
    "patch_object_store_access_keys",
    "delete_object_store_access_keys",
    "post_object_store_access_policies_object_store_users",
    "delete_object_store_access_policies_object_store_users",
)


def _lone():
    """The array of _scopes(), which answers a read of the arrays with itself."""
    array = _scopes()
    array.blade.get_arrays.return_value = _ok([_named("array1")])
    return array


def _user_writes(array):
    return [
        request[0] for request in array.blade.mock_calls if request[0] in USER_WRITES
    ]


class TestContextOnAnArrayWithoutFleets:
    """Below REST 2.17 an array has no fleets and no request carries a context.

    Every request of the task is carried out on the array that receives it.
    A context that names that array asks for just that. A context that names
    another array fails the task, whatever its state and in check mode,
    before the account is read and before anything is written.
    """

    def test_module_runs_with_the_check_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        assert (
            sys.modules[MOD].fail_if_context_without_fleet
            is real_common.fail_if_context_without_fleet
        )

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("api_version", ["2.15", "2.16"])
    @pytest.mark.parametrize("context", ["array2", "array1,array2", "fleet1"])
    @pytest.mark.parametrize("task,changed", CONTEXT_TASKS)
    def test_context_that_names_another_array_fails_before_any_request(
        self, task, changed, context, api_version, check_mode
    ):
        array = _lone()
        module = _module(check_mode=check_mode, context=context, **task)
        _run_task(module, array, api_version=api_version)

        assert _failure(module) == NO_FLEET.format(context, api_version)
        # neither the account nor the user was read: only the name of the array
        assert array.blade.mock_calls == [call.get_arrays()]
        _untouched(array)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("context", ["array1", "ARRAY1", " array1 "])
    @pytest.mark.parametrize("task,changed", CONTEXT_TASKS)
    def test_context_that_names_the_array_itself_is_carried_out_on_it(
        self, task, changed, context, check_mode
    ):
        """What the same task sends without a context, after one read of
        the name of the array."""
        array = _lone()
        module = _module(check_mode=check_mode, context=context, **task)
        _run_task(module, array, api_version="2.16")
        twin = _lone()
        plain = _module(check_mode=check_mode, **task)
        _run_task(plain, twin, api_version="2.16")

        assert _changed(module) is changed
        assert module.exit_json.call_args == plain.exit_json.call_args
        assert array.blade.mock_calls == [call.get_arrays()] + twin.blade.mock_calls
        assert twin.blade.get_arrays.call_count == 0
        assert _user_writes(array) == _user_writes(twin)
        assert bool(_user_writes(array)) is (changed and not check_mode)
        for request in array.blade.mock_calls:
            assert "context_names" not in request[2]
        assert array.users == twin.users
        assert sorted(array.keys) == sorted(twin.keys)

    @pytest.mark.parametrize("api_version", ["2.15", "2.16", "2.17", "2.30"])
    @pytest.mark.parametrize("task,changed", CONTEXT_TASKS)
    def test_task_without_a_context_does_not_read_the_name_of_the_array(
        self, task, changed, api_version
    ):
        array = _lone()
        module = _module(**task)
        _run_task(module, array, api_version=api_version)

        assert _changed(module) is changed
        assert array.blade.get_arrays.call_count == 0
        for request in array.blade.mock_calls:
            assert "context_names" not in request[2]

    @pytest.mark.parametrize("api_version", ["2.17", "2.24", "2.30"])
    @pytest.mark.parametrize("task,changed", CONTEXT_TASKS)
    def test_array_with_fleets_is_left_to_answer_for_the_context(
        self, task, changed, api_version
    ):
        """Unchanged: from REST 2.17 every request carries the context and
        the name of the array is not read for it."""
        array = _lone()
        module = _module(context="array2", **task)
        _run_task(module, array, api_version=api_version)

        assert _changed(module) is changed
        assert array.blade.get_arrays.call_count == 0
        assert array.blade.mock_calls
        for request in array.blade.mock_calls:
            assert request[2]["context_names"] == ["array2"]

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("state", ["present", "keystate", "absent", "remove_key"])
    @pytest.mark.parametrize(
        "answer,reason",
        [(_error(REFUSED), REFUSED), (_ok([]), "The array returned no name.")],
    )
    def test_name_of_the_array_that_cannot_be_read_fails_the_task(
        self, answer, reason, state, check_mode
    ):
        array = _lone()
        array.blade.get_arrays.return_value = answer
        module = _module(
            check_mode=check_mode, state=state, key_name=KEY_A, context="array2"
        )
        _run_task(module, array, api_version="2.16")

        assert _failure(module) == (
            "Failed to read the name of the array, which context array2 is "
            "compared with. Error: " + reason
        )
        assert array.blade.mock_calls == [call.get_arrays()]
        _untouched(array)

    @pytest.mark.parametrize("state", ["present", "keystate", "absent", "remove_key"])
    def test_name_that_is_no_user_is_settled_before_the_context(self, state):
        """What the names of the task alone decide comes before the array
        is contacted."""
        array = _lone()
        module = _module(state=state, name="user*", key_name=KEY_A, context="array2")
        ansible_module, get_system = _run_task(module, array, api_version="2.16")

        get_system.assert_not_called()
        assert array.blade.mock_calls == []
        if state in ("absent", "remove_key"):
            module.exit_json.assert_called_once_with(changed=False)
        else:
            assert "name names more than one object (user*)" in _failure(module)


class TestSecretOption:
    """The secret of an imported access key is kept out of logs and messages."""

    def test_imported_secret_is_never_logged(self):
        array = _Array(users=["acc1/user1"])
        with patch(MOD + ".purefb_argument_spec", return_value={}):
            ansible_module = _run(_module(), array)

        spec = ansible_module.call_args[0][0]
        assert spec["imported_secret"]["no_log"] is True
        # switches and the names of access keys are not secrets
        for option in ("access_key", "enable_key", "key_name", "imported_key"):
            assert spec[option]["no_log"] is False

    @pytest.mark.parametrize("users", [[], ["acc1/user1"]])
    def test_refused_import_does_not_show_the_secret(self, users):
        array = _Array(users=users)
        array.refuse["post_object_store_access_keys"] = REFUSED
        module = _module(imported_key=KEY_A, imported_secret=SECRET)
        _run(module, array)

        assert SECRET not in _failure(module)
        assert not [text for text in _warnings(module) if SECRET in text]
