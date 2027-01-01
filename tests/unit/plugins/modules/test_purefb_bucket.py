# Copyright: (c) 2026, Everpure Ansible Team <pure-ansible-team@everpuredata.com>
# GNU General Public License v3.0+ (see COPYING.GPLv3 or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Unit tests for purefb_bucket module."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import sys
import multiprocessing
import ctypes
from fnmatch import fnmatchcase
from types import SimpleNamespace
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

from plugins.module_utils.common import (
    context_not_in_fleet as real_context_not_in_fleet,
    human_to_bytes as real_human_to_bytes,
)
from plugins.module_utils.version import LooseVersion as RealLooseVersion
from plugins.modules.purefb_bucket import (
    main,
    _check_account,
    _check_one_name,
    _check_quota,
    _check_same_realm,
    _get_one,
    _realm_of,
)

MOD = "plugins.modules.purefb_bucket"
GIB = 1073741824

# Answers of the array, as it words them
NO_BUCKET = "Bucket does not exist."
NO_ACCOUNT = "Object store account does not exist."
OTHER_REALM = "Bucket must be created in the same realm as the account."
NO_REALM = "Realm does not exist."
QUOTA_RANGE = "The quota_limit for a bucket must be between 1 byte and 9.22 exabytes."
HARD_NO_QUOTA = (
    "A bucket cannot have hard_limit_enabled as True while quota_limit is unlimited."
)
NOT_PERMITTED = "Operation not permitted."
ONE_NAME = "Cannot process more than one name at a time."
# What a read answers for a pattern that matches nothing and for an empty name
NO_BUCKET_MATCH = "Bucket was not found."
NO_ACCOUNT_MATCH = "Object store account was not found."
NO_NAME = "Missing or invalid parameter."
# What every request answers for a context that names no array of the fleet
NOT_IN_FLEET = "Cannot find array in fleet"
NO_PUBLIC_RULE = "You don't have permissions to edit bucket policy."
# What a change of the object lock settings of a bucket is answered with
ONE_OF_TWO = (
    'Cannot specify only one of "default_retention" or "default_retention_mode". '
    "If one is specified, the other must also be specified."
)
LOCK_IS_OFF = (
    'Cannot set "default_retention" and "default_retention_mode" if object lock '
    "is not enabled."
)
LOCK_NEEDS_VERSIONING = (
    'Combination of object lock freeze locked objects "false" and versioning '
    '"none" is invalid.'
)
LOCK_AND_SUSPENDED = (
    'Combination of object lock "enabled" and versioning "suspended" is invalid.'
)
RETENTION_RANGE = (
    "Default retention must be a number between 1d and 36500d, but the actual "
    "input was {0}."
)
MODE_NEEDS_LOCK = (
    "Bucket eradication mode can only be set to retention based if object lock "
    "is enabled."
)
MS_PER_DAY = 86400000
# What a failure says of the new bucket after a setting of it was refused
NEW_REMOVED = " The new bucket has been removed."
NEW_LEFT = (
    " The new bucket could not be removed and is left without the settings the "
    "array refused. Error: "
)
NEW_NOT_ERADICATED = (
    " The new bucket could not be eradicated and is left without the settings "
    "the array refused. Error: "
)
NEW_DESTROYED = (
    " The new bucket has been destroyed but could not be eradicated. Error: "
)
NOT_RECOVERED = "Bucket cannot be recovered."
# The public_status of a bucket without a rule for all principals
NOT_PUBLIC = "bucket-and-objects-not-public"

# The only client methods the module may use. Anything else, such as an
# attribute the client does not have, raises AttributeError as the client does.
CLIENT_METHODS = [
    "get_fleets",
    "get_arrays",
    "get_realms",
    "get_object_store_accounts",
    "get_buckets",
    "post_buckets",
    "patch_buckets",
    "delete_buckets",
    "post_buckets_bucket_access_policies",
    "post_buckets_bucket_access_policies_rules",
]

MODELS = (
    "BucketPost",
    "BucketPatch",
    "ReferenceWritable",
    "BucketEradicationConfig",
    "ObjectLockConfigRequestBody",
    "PublicAccessConfig",
    "BucketAccessPolicyPost",
    "BucketAccessPolicyRulePost",
    "BucketAccessPolicyRulePrincipal",
)


def _params(**overrides):
    params = {
        "name": "foo",
        "account": "bar",
        "state": "present",
        "eradicate": False,
        "mode": None,
        "versioning": None,
        "quota": None,
        "hard_limit": None,
        "retention_lock": "unlocked",
        "retention_mode": None,
        "default_retention": None,
        "object_lock_enabled": False,
        "freeze_locked_objects": False,
        "block_new_public_policies": None,
        "block_public_access": None,
        "eradication_mode": None,
        "eradication_delay": None,
        "manual_eradication": None,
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
    return SimpleNamespace(status_code=200, items=items if items is not None else [])


def _error(message, status_code=400):
    """An error answer: it has errors and, like the client's, no items."""
    return SimpleNamespace(
        status_code=status_code, errors=[SimpleNamespace(message=message)]
    )


def _error_message(res, default="Unknown error"):
    errors = list(getattr(res, "errors", None) or [])
    return errors[0].message if errors else default


def _human_to_bytes(size):
    units = {"B": 1, "K": 1024, "M": 1024**2, "G": 1024**3, "T": 1024**4, "P": 1024**5}
    number, unit = size[:-1], size[-1].upper()
    if number.isdigit() and unit in units:
        return int(number) * units[unit]
    return 0


def _account(
    name,
    quota=None,
    hard=False,
    default_quota=None,
    default_hard=False,
    block_policies=False,
    block_access=False,
):
    """An object store account as the array returns it."""
    return SimpleNamespace(
        id="id-of-account-" + name.lower(),
        name=name,
        quota_limit=quota,
        hard_limit_enabled=hard,
        bucket_defaults=SimpleNamespace(
            quota_limit=default_quota, hard_limit_enabled=default_hard
        ),
        public_access_config=SimpleNamespace(
            block_new_public_policies=block_policies, block_public_access=block_access
        ),
    )


def _bucket(name, account, quota=None, hard=False, destroyed=False, versioning="none"):
    """A bucket as the array returns it; quota_limit is unset when unlimited."""
    return SimpleNamespace(
        id="id-of-bucket-" + name.lower(),
        name=name,
        account=SimpleNamespace(
            id=account.id, name=account.name, resource_type="object-store-accounts"
        ),
        bucket_type="multi-site-writable",
        destroyed=destroyed,
        quota_limit=quota,
        hard_limit_enabled=hard,
        versioning=versioning,
        retention_lock="unlocked",
        object_lock_config=SimpleNamespace(
            enabled=False,
            freeze_locked_objects=False,
            default_retention_mode=None,
            default_retention=None,
        ),
        public_access_config=SimpleNamespace(
            block_new_public_policies=True, block_public_access=True
        ),
        eradication_config=SimpleNamespace(
            eradication_delay=86400000,
            eradication_mode="permission-based",
            manual_eradication="enabled",
        ),
    )


class _Array:
    """A small stateful stand-in for the array.

    Names are matched without regard to case or to blanks around them, and a
    read of a missing name is a 400, as on the array. A name with a comma is
    a list of names: a read answers with every object of the list, sorted by
    name, or with a 400 when one of them is missing, and a change or an
    eradication of a bucket is refused for more than one name. A read ignores
    the empty and the repeated names of a list, and so does a change or an
    eradication, which acts on the one name that is left. A read takes * as
    a pattern and answers with every object that matches it, or with "was
    not found"; a change or an eradication does not. A name that is empty
    is refused. login stands in for get_system. A new bucket takes the limits
    the request leaves out from the bucket defaults of its account. A request
    that would leave a bucket with a hard limit and no quota is refused and
    changes nothing. Every write is recorded in writes as (verb, name, body)
    and changes the state a later read returns.

    refuse maps a client method to the message it answers with instead of
    acting; hidden names are missed by a read although they exist; fleet is
    the name of the local array when it is a member of a fleet, and name is
    its name when it is in none.

    realms are the realms that exist: those of the accounts and any more that
    are given. scope is the realm of a realm-scoped administrator and is None
    for the array administrator. To a realm-scoped administrator the array
    answers "does not exist" for every account and bucket outside of its
    realm, lists a realm outside of its scope as nothing, and still says
    "Realm does not exist." for a name that is no realm. A realm in
    destroyed_realms is listed as destroyed to the array administrator; it
    holds nothing, because only an empty realm can be destroyed.

    An account that blocks new public policies refuses a bucket access policy
    rule for all principals on its buckets. The bucket, its own public-access
    settings and the empty policy are accepted before that.

    A bucket is read with its public_status: not public without a rule for
    all principals, whatever the blocks are; with that rule, restricted to
    the users of the account while the bucket or its account blocks public
    access, and public otherwise. status is False for an array whose buckets
    carry no public_status.

    A new bucket is created in the account the request names as it is sent:
    another letter case is that account, blanks around the name are not. A
    read finds the account whatever the blanks around its name.

    A bucket has a default retention period and a default retention mode or
    neither: a change that would leave it with one of the two is refused,
    whichever of them the request holds, and changes nothing. With strict
    set, the other rules of the object lock settings are kept as well: a
    default retention needs object lock and is at most 36500 days, object
    lock needs versioning to be enabled, and the retention-based eradication
    mode needs object lock. refuse_change is a function that is given the
    body of a change of a bucket and returns the message the change is
    refused with, or None, so that one request of a task can be refused and
    the next accepted.
    """

    def __init__(self, accounts=(), buckets=(), fleet=None, realms=(), scope=None):
        self.accounts = dict((item.name.lower(), item) for item in accounts)
        self.buckets = dict((item.name.lower(), item) for item in buckets)
        self.realms = set(realm.lower() for realm in realms)
        self.realms.update(
            key.rpartition("::")[0] for key in self.accounts if "::" in key
        )
        self.scope = scope
        self.fleet = fleet
        self.name = "array1"
        self.refuse = {}
        self.hidden = set()
        self.writes = []
        self.contexts = []
        self.rules = {}
        self.status = True
        self.strict = False
        self.refuse_change = None
        self.destroyed_realms = set()
        self.client = Mock(spec=CLIENT_METHODS)
        for method in CLIENT_METHODS:
            getattr(self.client, method).side_effect = getattr(self, "_" + method)
        self.login = Mock(return_value=self.client)

    def _seen(self, method, kwargs):
        self.contexts.append(kwargs.get("context_names"))
        if method in self.refuse:
            return _error(self.refuse[method])
        return None

    def _shown(self, key):
        """Whether the identity of the task is shown the object of this name"""
        return self.scope is None or key.rpartition("::")[0] == self.scope

    def _get_fleets(self, **kwargs):
        return _ok([SimpleNamespace(name="fleet1")] if self.fleet else [])

    def _get_arrays(self, **kwargs):
        if "get_arrays" in self.refuse:
            return _error(self.refuse["get_arrays"])
        return _ok([SimpleNamespace(name=self.fleet or self.name)])

    def _get_realms(self, **kwargs):
        refused = self._seen("get_realms", kwargs)
        if refused:
            return refused
        key = kwargs["names"][0].strip().lower()
        if key not in self.realms:
            return _error(NO_REALM)
        if self.scope is not None and key != self.scope:
            return _ok()
        return _ok([SimpleNamespace(name=key, destroyed=key in self.destroyed_realms)])

    def _get_object_store_accounts(self, **kwargs):
        refused = self._seen("get_object_store_accounts", kwargs)
        if refused:
            return refused
        keys, missing = self._read(self.accounts, kwargs["names"][0])
        if missing:
            return _error(
                {"name": NO_NAME, "match": NO_ACCOUNT_MATCH}.get(missing, NO_ACCOUNT)
            )
        return _ok(sorted((self.accounts[key] for key in keys), key=self._by_name))

    def _get_buckets(self, **kwargs):
        refused = self._seen("get_buckets", kwargs)
        if refused:
            return refused
        keys, missing = self._read(self.buckets, kwargs["names"][0])
        if missing:
            return _error(
                {"name": NO_NAME, "match": NO_BUCKET_MATCH}.get(missing, NO_BUCKET)
            )
        for key in keys:
            if self.status:
                self.buckets[key].public_status = self._public_status(key)
        return _ok(sorted((self.buckets[key] for key in keys), key=self._by_name))

    def _public_status(self, key):
        """The public_status the array reports for a bucket"""
        bucket = self.buckets[key]
        if not any(rule["principals"].get("all") for rule in self.rules.get(key, [])):
            return NOT_PUBLIC
        account = self.accounts.get(bucket.account.name.lower())
        config = getattr(account, "public_access_config", None)
        if bucket.public_access_config.block_public_access or getattr(
            config, "block_public_access", False
        ):
            return "only-authorized-users-of-this-account"
        return "public"

    @staticmethod
    def _keys(name):
        """The objects a name addresses: a comma separates the names of a list"""
        keys = []
        for part in name.split(","):
            key = part.strip().lower()
            # a read ignores the empty and the repeated names of a list
            if key and key not in keys:
                keys.append(key)
        return keys

    def _read(self, store, name):
        """The keys of the objects a read of a name answers with.

        Returns (keys, None), or (None, why) for a read the array refuses:
        "name" for an empty name, "match" for a pattern without a match and
        "object" for a name without an object.
        """
        wanted = self._keys(name)
        if not wanted:
            return None, "name"
        found = []
        for key in wanted:
            if "*" in key:
                keys = sorted(stored for stored in store if fnmatchcase(stored, key))
            else:
                keys = [key] if key in store else []
            keys = [key for key in keys if key not in self.hidden and self._shown(key)]
            if not keys:
                return None, "match" if "*" in key else "object"
            found.extend(key for key in keys if key not in found)
        return found, None

    @staticmethod
    def _by_name(item):
        return item.name

    def _post_buckets(self, **kwargs):
        name = kwargs["names"][0]
        body = kwargs["bucket"]
        self.writes.append(("POST", name, body))
        refused = self._seen("post_buckets", kwargs)
        if refused:
            return refused
        assert "," not in name, "POST for a list of names"
        name = name.strip()
        # the account of a new bucket is taken as it is sent
        account = self.accounts.get(body["account"]["name"].lower())
        if account is None:
            return _error(NO_ACCOUNT)
        if name.rpartition("::")[0].lower() != account.name.rpartition("::")[0].lower():
            return _error(OTHER_REALM)
        assert name.lower() not in self.buckets, "POST for a bucket that exists"
        quota = body.get("quota_limit", account.bucket_defaults.quota_limit)
        if quota is not None and quota != "" and int(quota) < 1:
            return _error(QUOTA_RANGE)
        hard = body.get(
            "hard_limit_enabled", account.bucket_defaults.hard_limit_enabled
        )
        if hard and not quota:
            return _error(HARD_NO_QUOTA)
        bucket = _bucket(name, account, quota=int(quota) if quota else None, hard=hard)
        bucket.bucket_type = body.get("bucket_type") or "multi-site-writable"
        self.buckets[name.lower()] = bucket
        return _ok([bucket])

    def _patch_buckets(self, **kwargs):
        name = kwargs["names"][0]
        body = kwargs["bucket"]
        self.writes.append(("PATCH", name, body))
        refused = self._seen("patch_buckets", kwargs)
        if refused:
            return refused
        keys = self._keys(name)
        if len(keys) > 1:
            return _error(ONE_NAME)
        bucket = self.buckets.get(keys[0]) if keys else None
        if bucket is None:
            return _error(NO_BUCKET)
        quota = body.get("quota_limit", bucket.quota_limit)
        hard = body.get("hard_limit_enabled")
        if hard is None:
            hard = bucket.hard_limit_enabled
        if hard and not quota:
            return _error(HARD_NO_QUOTA)
        if self.refuse_change and self.refuse_change(body):
            return _error(self.refuse_change(body))
        refused = self._lock_refusal(bucket, body)
        if refused:
            return _error(refused)
        for key in ("destroyed", "versioning", "retention_lock", "hard_limit_enabled"):
            if body.get(key) is not None:
                setattr(bucket, key, body[key])
        if "quota_limit" in body:
            bucket.quota_limit = (
                int(body["quota_limit"]) if body["quota_limit"] else None
            )
        for key, value in (body.get("public_access_config") or {}).items():
            if value is not None:
                setattr(bucket.public_access_config, key, value)
        for key, value in (body.get("object_lock_config") or {}).items():
            if key == "default_retention":
                value = int(value) if value else None
            elif key == "default_retention_mode":
                value = value or None
            elif value is None:
                continue
            setattr(bucket.object_lock_config, key, value)
        mode = (body.get("eradication_config") or {}).get("eradication_mode")
        if mode:
            bucket.eradication_config.eradication_mode = mode
        return _ok([bucket])

    def _lock_refusal(self, bucket, body):
        """The message a change of the object lock settings is refused with"""
        lock = body.get("object_lock_config") or {}
        current = bucket.object_lock_config
        mode = current.default_retention_mode
        retention = current.default_retention
        if lock.get("default_retention_mode") is not None:
            mode = lock["default_retention_mode"] or None
        if lock.get("default_retention") is not None:
            retention = int(lock["default_retention"] or 0) or None
        asked = [
            key
            for key in ("default_retention_mode", "default_retention")
            if lock.get(key) is not None
        ]
        if asked and bool(mode) != bool(retention):
            return ONE_OF_TWO
        if not self.strict:
            return None
        enabled = current.enabled or bool(lock.get("enabled"))
        versioning = body.get("versioning") or bucket.versioning
        if retention and retention > 36500 * MS_PER_DAY:
            return RETENTION_RANGE.format(retention // MS_PER_DAY)
        if retention and not enabled:
            return LOCK_IS_OFF
        if enabled and versioning == "none":
            return LOCK_NEEDS_VERSIONING
        if enabled and versioning == "suspended":
            return LOCK_AND_SUSPENDED
        mode = (body.get("eradication_config") or {}).get("eradication_mode")
        if mode == "retention-based" and not enabled:
            return MODE_NEEDS_LOCK
        return None

    def _delete_buckets(self, **kwargs):
        name = kwargs["names"][0]
        self.writes.append(("DELETE", name, None))
        refused = self._seen("delete_buckets", kwargs)
        if refused:
            return refused
        keys = self._keys(name)
        if len(keys) > 1:
            return _error(ONE_NAME)
        if not keys or keys[0] not in self.buckets:
            return _error(NO_BUCKET)
        key = keys[0]
        assert self.buckets[key].destroyed, "eradication of a live bucket"
        del self.buckets[key]
        return _ok()

    def _post_buckets_bucket_access_policies(self, **kwargs):
        self.writes.append(("POST policy", kwargs["bucket_names"][0], kwargs["policy"]))
        return self._seen("post_buckets_bucket_access_policies", kwargs) or _ok()

    def _post_buckets_bucket_access_policies_rules(self, **kwargs):
        name = kwargs["bucket_names"][0]
        rule = kwargs["rule"]
        self.writes.append(("POST rule", name, rule))
        refused = self._seen("post_buckets_bucket_access_policies_rules", kwargs)
        if refused:
            return refused
        key = name.strip().lower()
        account = self.accounts[self.buckets[key].account.name.lower()]
        config = getattr(account, "public_access_config", None)
        if rule["principals"].get("all") and getattr(
            config, "block_new_public_policies", False
        ):
            return _error(NO_PUBLIC_RULE)
        self.rules.setdefault(key, []).append(rule)
        return _ok()

    def bucket(self, name):
        return self.buckets[name.strip().lower()]

    def sent(self, verb):
        """The bodies of the requests of one kind, in the order they were sent."""
        return [body for kind, name, body in self.writes if kind == verb]


def _run(module, array, api_version="2.30", has_sdk=True):
    """Run main() against the array stand-in at the given REST version."""
    patches = [
        patch(MOD + ".AnsibleModule", return_value=module),
        patch(MOD + ".get_system", array.login),
        patch(MOD + ".context_not_in_fleet", side_effect=real_context_not_in_fleet),
        patch(MOD + ".get_rest_api_version", return_value=api_version),
        patch(MOD + ".LooseVersion", RealLooseVersion),
        patch(MOD + ".HAS_PYPURECLIENT", has_sdk),
        patch(MOD + ".get_error_message", side_effect=_error_message),
        patch(MOD + ".human_to_bytes", side_effect=_human_to_bytes),
    ]
    # request models become plain dicts, so that bodies can be compared
    patches += [
        patch(MOD + "." + model, side_effect=lambda **kw: kw) for model in MODELS
    ]
    for item in patches:
        item.start()
    try:
        main()
    except SystemExit:
        pass
    finally:
        for item in reversed(patches):
            item.stop()


def _changed(module):
    module.fail_json.assert_not_called()
    module.exit_json.assert_called_once()
    return module.exit_json.call_args[1]["changed"]


def _failure(module):
    """The message of the one and only fail_json; nothing may exit after it."""
    module.fail_json.assert_called_once()
    module.exit_json.assert_not_called()
    return module.fail_json.call_args[1]["msg"]


def _twins():
    """The same bucket name at array level and in a realm, each with a quota."""
    array_account = _account("bar")
    realm_account = _account("tenant1::bar")
    return _Array(
        accounts=[
            array_account,
            realm_account,
            _account("other"),
            _account("tenant1::other"),
        ],
        buckets=[
            _bucket("foo", array_account, quota=2 * GIB),
            _bucket("tenant1::foo", realm_account, quota=GIB),
        ],
    )


# every way a task can address an existing bucket: state, eradicate, destroyed
ADDRESSED = [
    ("present", False, False),
    ("absent", False, False),
    ("absent", True, False),
    ("present", False, True),
    ("absent", True, True),
]

PRESENT_ADDRESSED = [item for item in ADDRESSED if item[0] == "present"]
ABSENT_ADDRESSED = [item for item in ADDRESSED if item[0] == "absent"]

# an id a bucket carries for its account that the account of that name does
# not have
ANOTHER_ID = "another-id-for-the-account"

# what the message of a removing task ends with when it removed nothing
NOTHING_REMOVED = " Nothing was removed."


def _refusal(module, state):
    """What a task says about a bucket that is not the bucket it names.

    The task fails, except with state absent: the bucket of the task is not
    there, which is no change, and the message says that nothing was removed.
    """
    if state != "absent":
        return _failure(module)
    assert _changed(module) is False
    result = module.exit_json.call_args[1]
    assert sorted(result) == ["changed", "msg"]
    assert result["msg"].endswith(NOTHING_REMOVED)
    module.warn.assert_not_called()
    return result["msg"][: -len(NOTHING_REMOVED)]


def _no_name(option, value, why="pattern"):
    """The warning of a removing task for a value that is the name of no object"""
    reason = {
        "pattern": "the array reads a comma as a separator of names and * as a pattern",
        "empty": "it is empty",
        "control": "it holds a control character",
    }[why]
    return (
        "{0} {1!r} is not the name of one object: {2}. "
        "Nothing was removed.".format(option, value, reason)
    )


class TestHelpers:
    """The private helpers"""

    @pytest.mark.parametrize(
        "name,realm",
        [
            ("foo", ""),
            ("tenant1::foo", "tenant1"),
            ("a::b::foo", "a::b"),
            (" foo", ""),
            (" tenant1::foo", "tenant1"),
        ],
    )
    def test_realm_of(self, name, realm):
        assert _realm_of(name) == realm

    @pytest.mark.parametrize("name", ["foo", "tenant1::foo", " foo "])
    def test_one_name_is_accepted(self, name):
        module = _module(name=name)
        _check_one_name(module)
        module.fail_json.assert_not_called()

    @pytest.mark.parametrize("name", ["foo,baz", "tenant1::foo,foo", "foo,"])
    def test_list_of_names_is_refused(self, name):
        module = _module(name=name)
        with pytest.raises(SystemExit):
            _check_one_name(module)
        assert module.fail_json.call_args[1]["msg"] == (
            "Bucket {0} is a list of names: a comma separates names, and a task "
            "manages one bucket.".format(name)
        )

    @pytest.mark.parametrize(
        "name", ["fo*", "*", "*foo", " f*o ", "tenant1::fo*", "*::foo", "t*::foo"]
    )
    def test_pattern_is_refused(self, name):
        module = _module(name=name)
        with pytest.raises(SystemExit):
            _check_one_name(module)
        assert module.fail_json.call_args[1]["msg"] == (
            "Bucket {0} is a pattern: the array reads * as any characters, and a "
            "task manages one bucket.".format(name)
        )

    def test_list_of_patterns_is_refused_as_a_list(self):
        module = _module(name="fo*,ba*")
        with pytest.raises(SystemExit):
            _check_one_name(module)
        assert "is a list of names" in module.fail_json.call_args[1]["msg"]

    @pytest.mark.parametrize(
        "name,account",
        [
            ("foo", "bar"),
            ("tenant1::foo", "tenant1::bar"),
            ("TENANT1::foo", "tenant1::bar"),
            (" tenant1::foo", "tenant1::bar"),
            ("tenant1::foo", " tenant1::bar"),
        ],
    )
    def test_same_realm_is_accepted(self, name, account):
        module = _module(name=name, account=account)
        _check_same_realm(module)
        module.fail_json.assert_not_called()

    @pytest.mark.parametrize(
        "name,account,hint",
        [
            ("foo", "tenant1::bar", "is named tenant1::<bucket>"),
            ("tenant1::foo", "bar", "named tenant1::<account>"),
            ("tenant2::foo", "tenant1::bar", "is named tenant1::<bucket>"),
        ],
    )
    def test_other_realm_is_refused(self, name, account, hint):
        module = _module(name=name, account=account)
        with pytest.raises(SystemExit):
            _check_same_realm(module)
        msg = module.fail_json.call_args[1]["msg"]
        assert "must be in the same realm" in msg
        assert name in msg and account in msg and hint in msg

    def test_account_with_the_same_id_is_the_owner(self):
        account = _account("bar")
        module = _module(account="BAR")
        _check_account(module, _bucket("foo", account), account)
        module.fail_json.assert_not_called()

    def test_another_account_is_not_the_owner(self):
        module = _module(account="other")
        with pytest.raises(SystemExit):
            _check_account(module, _bucket("foo", _account("bar")), _account("other"))
        assert module.fail_json.call_args[1]["msg"] == (
            "Bucket foo belongs to Object Store Account bar, not other."
        )

    @pytest.mark.parametrize("asked,same", [("BAR", True), ("other", False)])
    def test_names_decide_when_an_id_is_missing(self, asked, same):
        bucket = _bucket("foo", _account("bar"))
        bucket.account.id = None
        module = _module(account=asked)
        if same:
            _check_account(module, bucket, _account(asked))
            module.fail_json.assert_not_called()
        else:
            with pytest.raises(SystemExit):
                _check_account(module, bucket, _account(asked))

    def test_bucket_without_an_account_reference_is_not_judged(self):
        bucket = _bucket("foo", _account("bar"))
        bucket.account = None
        module = _module(account="other")
        _check_account(module, bucket, _account("other"))
        module.fail_json.assert_not_called()

    @pytest.mark.parametrize(
        "stored,asked",
        [
            ("bar", "bar"),
            ("bar", "BAR"),
            ("bar", " bar "),
            ("tenant1::bar", "tenant1::bar"),
            ("tenant1::bar", "TENANT1::Bar"),
        ],
    )
    def test_account_of_the_same_name_is_the_owner_whatever_the_id(self, stored, asked):
        bucket = _bucket("foo", _account(stored))
        bucket.account.id = ANOTHER_ID
        module = _module(account=asked)
        _check_account(module, bucket, _account(stored))
        module.fail_json.assert_not_called()

    @pytest.mark.parametrize("carried_id", [ANOTHER_ID, None])
    @pytest.mark.parametrize(
        "stored,asked",
        [
            ("bar", "tenant1::bar"),
            ("BAR", "tenant1::bar"),
            (" bar ", "TENANT1::Bar"),
        ],
    )
    def test_bare_account_name_is_the_account_in_the_realm_of_the_task(
        self, stored, asked, carried_id
    ):
        bucket = _bucket("tenant1::foo", _account("tenant1::bar"))
        bucket.account.name = stored
        bucket.account.id = carried_id
        module = _module(name="tenant1::foo", account=asked)
        _check_account(module, bucket, _account(asked))
        module.fail_json.assert_not_called()

    @pytest.mark.parametrize("carried_id", [ANOTHER_ID, None])
    def test_bare_name_the_array_returned_for_a_realm_account_is_that_account(
        self, carried_id
    ):
        # the task spells the account in a way only the array resolves, and
        # the array returns the account under its bare name
        bucket = _bucket("tenant1::foo", _account("tenant1::bar"))
        bucket.account.id = carried_id
        module = _module(name="tenant1::foo", account="tenant1::bar,")
        _check_account(module, bucket, _account("bar"))
        module.fail_json.assert_not_called()

    @pytest.mark.parametrize(
        "carried_id",
        ["id-of-account-bar", "id-of-account-tenant1::bar", ANOTHER_ID, None],
    )
    @pytest.mark.parametrize("asked", ["bar", " Bar", "BAR"])
    def test_realm_account_is_not_the_array_level_account_of_that_name(
        self, asked, carried_id
    ):
        bucket = _bucket("foo", _account("tenant1::bar"))
        bucket.account.id = carried_id
        module = _module(account=asked)
        with pytest.raises(SystemExit):
            _check_account(module, bucket, _account("bar"))
        assert module.fail_json.call_args[1]["msg"] == (
            "Bucket foo belongs to Object Store Account tenant1::bar, not "
            "{0}.".format(asked)
        )

    @pytest.mark.parametrize("carried_id", [ANOTHER_ID, None])
    @pytest.mark.parametrize(
        "name,stored,asked,found",
        [
            # the array answered a task at array level with an account in a realm
            ("foo", "bar", "bar,", "tenant1::bar"),
            ("foo", "bar", "ba*", "tenant1::bar"),
            # the bucket carries an account of another realm than the task names
            ("tenant1::foo", "tenant2::bar", "tenant1::bar,", "bar"),
            ("tenant1::foo", "tenant2::bar", "tenant1::bar,", "tenant1::bar"),
            # the array answered a task in a realm with an account of another realm
            ("tenant1::foo", "bar", "tenant1::bar,", "tenant2::bar"),
            ("tenant1::foo", "tenant2::bar", "tenant1::bar,", "tenant2::bar"),
        ],
    )
    def test_account_outside_the_realm_of_the_task_is_not_the_owner(
        self, name, stored, asked, found, carried_id
    ):
        bucket = _bucket(name, _account(stored))
        bucket.account.id = carried_id
        module = _module(name=name, account=asked)
        with pytest.raises(SystemExit):
            _check_account(module, bucket, _account(found))
        assert module.fail_json.call_args[1]["msg"] == (
            "Bucket {0} belongs to Object Store Account {1}, not {2}.".format(
                name, stored, asked
            )
        )

    @pytest.mark.parametrize("carried_id", ["id-of-account-bar", ANOTHER_ID, None])
    @pytest.mark.parametrize(
        "stored,asked",
        [
            ("bar", "other"),
            ("bar", "tenant1::other"),
            ("tenant1::bar", "tenant1::other"),
            ("tenant1::bar", "other"),
            ("tenant2::bar", "tenant1::bar"),
        ],
    )
    def test_account_of_another_name_is_not_the_owner_whatever_the_id(
        self, stored, asked, carried_id
    ):
        bucket = _bucket("foo", _account(stored))
        bucket.account.id = carried_id
        module = _module(account=asked)
        with pytest.raises(SystemExit):
            _check_account(module, bucket, _account(asked))
        assert module.fail_json.call_args[1]["msg"] == (
            "Bucket foo belongs to Object Store Account {0}, not {1}.".format(
                stored, asked
            )
        )

    def test_ids_decide_for_a_bucket_without_an_account_name(self):
        account = _account("bar")
        bucket = _bucket("foo", account)
        bucket.account.name = None
        module = _module()
        _check_account(module, bucket, account)
        module.fail_json.assert_not_called()

    def test_another_id_without_an_account_name_is_not_the_owner(self):
        bucket = _bucket("foo", _account("bar"))
        bucket.account.name = None
        module = _module(account="other")
        with pytest.raises(SystemExit):
            _check_account(module, bucket, _account("other"))
        assert module.fail_json.call_args[1]["msg"] == (
            "Bucket foo belongs to the Object Store Account with id "
            "id-of-account-bar, not to other, whose id is id-of-account-other."
        )

    @pytest.mark.parametrize(
        "carried_id,account_id",
        [(None, "id-of-account-other"), ("id-of-account-bar", None), (None, None)],
    )
    def test_bucket_without_an_account_name_or_an_id_is_not_judged(
        self, carried_id, account_id
    ):
        bucket = _bucket("foo", _account("bar"))
        bucket.account.name = None
        bucket.account.id = carried_id
        account = _account("other")
        account.id = account_id
        module = _module(account="other")
        _check_account(module, bucket, account)
        module.fail_json.assert_not_called()

    def test_get_one_returns_the_item(self):
        item = object()
        assert _get_one(_module(), _ok([item]), "Object Store Bucket", "foo") is item

    def test_get_one_without_items_is_absent(self):
        assert _get_one(_module(), _ok([]), "Object Store Bucket", "foo") is None

    def test_get_one_fails_on_more_than_one_item(self):
        module = _module()
        with pytest.raises(SystemExit):
            _get_one(
                module, _ok([object(), object()]), "Object Store Account", "bar,other"
            )
        assert module.fail_json.call_args[1]["msg"] == (
            "Object Store Account bar,other matches 2 objects. The name of one "
            "Object Store Account is needed."
        )

    @pytest.mark.parametrize("message", [NO_BUCKET, NO_ACCOUNT, NO_REALM])
    def test_get_one_does_not_exist_is_absent(self, message):
        module = _module()
        with patch(MOD + ".get_error_message", side_effect=_error_message):
            assert (
                _get_one(module, _error(message), "Object Store Bucket", "foo") is None
            )
        module.fail_json.assert_not_called()

    @pytest.mark.parametrize("context", ["", "array9"])
    def test_get_one_fails_on_any_other_answer(self, context):
        module = _module(context=context)
        with patch(MOD + ".get_error_message", side_effect=_error_message), patch(
            MOD + ".context_not_in_fleet", side_effect=real_context_not_in_fleet
        ):
            with pytest.raises(SystemExit):
                _get_one(
                    module, _error(NOT_PERMITTED, 403), "Object Store Bucket", "foo"
                )
        assert module.fail_json.call_args[1]["msg"] == (
            "Failed to get Object Store Bucket foo. Error: Operation not permitted."
        )

    def test_get_one_names_a_context_that_is_not_in_the_fleet(self):
        module = _module(context="array9")
        with patch(MOD + ".get_error_message", side_effect=_error_message), patch(
            MOD + ".context_not_in_fleet", side_effect=real_context_not_in_fleet
        ):
            with pytest.raises(SystemExit):
                _get_one(module, _error(NOT_IN_FLEET), "Object Store Bucket", "foo")
        assert module.fail_json.call_args[1]["msg"] == (
            "Array array9 named in context is not in the fleet. Error: Cannot find "
            "array in fleet"
        )


class TestSameRealm:
    """A bucket and an account that are not in the same realm are refused"""

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("state,eradicate,destroyed", ADDRESSED)
    @pytest.mark.parametrize(
        "name,account,namesake",
        [
            ("foo", "tenant1::bar", "foo"),
            ("tenant1::foo", "bar", "tenant1::foo"),
            ("tenant1::foo", "tenant2::bar", "tenant1::foo"),
        ],
    )
    def test_namesake_outside_the_realm_of_the_account_is_left_alone(
        self, name, account, namesake, state, eradicate, destroyed, check_mode
    ):
        array = _twins()
        array.accounts["tenant2::bar"] = _account("tenant2::bar")
        array.bucket(namesake).destroyed = destroyed
        before = (array.bucket(namesake).quota_limit, destroyed)
        module = _module(
            check_mode=check_mode,
            name=name,
            account=account,
            state=state,
            eradicate=eradicate,
            quota="3G",
        )
        _run(module, array)
        if state == "absent":
            # no bucket of that name can belong to the account: nothing to remove
            assert _changed(module) is False
            assert module.exit_json.call_args[1]["msg"].startswith(
                "Bucket {0} cannot belong to Object Store Account {1}: a bucket "
                "and its account must be in the same realm.".format(name, account)
            )
            assert module.exit_json.call_args[1]["msg"].endswith(
                " Nothing was removed."
            )
            module.warn.assert_not_called()
        else:
            assert "must be in the same realm" in _failure(module)
        # decided from the names: the array is not even asked
        array.login.assert_not_called()
        assert array.client.mock_calls == []
        after = array.bucket(namesake)
        assert (after.quota_limit, after.destroyed) == before

    def test_bucket_is_not_created_for_such_a_pair(self):
        array = _Array(accounts=[_account("tenant1::bar")])
        module = _module(name="foo", account="tenant1::bar")
        _run(module, array)
        assert _failure(module) == (
            "Bucket foo cannot belong to Object Store Account tenant1::bar: a "
            "bucket and its account must be in the same realm. A bucket of this "
            "account is named tenant1::<bucket>."
        )
        assert array.writes == []


class TestAccountOwnership:
    """A bucket of another account is not the bucket the task describes"""

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("state,eradicate,destroyed", ADDRESSED)
    @pytest.mark.parametrize(
        "name,account,owner",
        [("foo", "other", "bar"), ("tenant1::foo", "tenant1::other", "tenant1::bar")],
    )
    def test_bucket_of_another_account_is_left_alone(
        self, name, account, owner, state, eradicate, destroyed, check_mode
    ):
        array = _twins()
        array.bucket(name).destroyed = destroyed
        before = (array.bucket(name).quota_limit, destroyed)
        module = _module(
            check_mode=check_mode,
            name=name,
            account=account,
            state=state,
            eradicate=eradicate,
            quota="3G",
        )
        _run(module, array)
        message = "Bucket {0} belongs to Object Store Account {1}, not {2}.".format(
            name, owner, account
        )
        if state == "absent":
            # the bucket of the account the task names is not there
            assert _changed(module) is False
            assert module.exit_json.call_args[1] == {
                "changed": False,
                "msg": message + " Nothing was removed.",
            }
            module.warn.assert_not_called()
        else:
            assert _failure(module) == message
        assert array.writes == []
        after = array.bucket(name)
        assert (after.quota_limit, after.destroyed) == before

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("eradicate,destroyed", [(False, False), (True, True)])
    def test_bucket_of_an_account_with_another_id_is_not_removed(
        self, eradicate, destroyed, check_mode
    ):
        # a bucket that carries no account name is judged by the id it carries
        array = _twins()
        bucket = array.bucket("foo")
        bucket.destroyed = destroyed
        bucket.account.name = None
        bucket.account.id = ANOTHER_ID
        module = _module(check_mode=check_mode, state="absent", eradicate=eradicate)
        _run(module, array)
        assert _changed(module) is False
        assert module.exit_json.call_args[1]["msg"] == (
            "Bucket foo belongs to the Object Store Account with id {0}, not to "
            "bar, whose id is id-of-account-bar. Nothing was removed.".format(
                ANOTHER_ID
            )
        )
        assert array.writes == []
        assert array.bucket("foo").destroyed is destroyed


class TestAccountByName:
    """The account name a bucket carries decides whose bucket it is.

    A bucket can carry, for its account, an id that the account of that name
    does not have. It is still the bucket of that account and is managed; a
    bucket that carries the name of another account is left alone whatever
    the ids are.
    """

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("state,eradicate,destroyed", ADDRESSED)
    @pytest.mark.parametrize(
        "name,account", [("foo", "bar"), ("tenant1::foo", "tenant1::bar")]
    )
    def test_bucket_carrying_another_id_for_its_account_is_managed(
        self, name, account, state, eradicate, destroyed, check_mode
    ):
        array = _twins()
        twin = "foo" if name != "foo" else "tenant1::foo"
        array.bucket(name).account.id = ANOTHER_ID
        array.bucket(name).destroyed = destroyed
        quota = array.bucket(name).quota_limit
        twin_quota = array.bucket(twin).quota_limit
        params = dict(name=name, account=account, state=state, eradicate=eradicate)
        modify = state == "present" and not destroyed
        if modify:
            params["quota"] = "3G"
        module = _module(check_mode=check_mode, **params)
        _run(module, array)
        assert _changed(module) is True
        if check_mode:
            assert array.writes == []
            after = array.bucket(name)
            assert (after.quota_limit, after.destroyed) == (quota, destroyed)
        elif eradicate:
            assert name not in array.buckets
        else:
            after = array.bucket(name)
            assert after.destroyed is (state == "absent")
            assert after.quota_limit == (3 * GIB if modify else quota)
        if not check_mode:
            again = _module(**params)
            _run(again, array)
            assert _changed(again) is False
        # the bucket of the same leaf name outside the realm is not touched
        assert array.bucket(twin).quota_limit == twin_quota
        assert array.bucket(twin).destroyed is False

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("state,eradicate,destroyed", ADDRESSED)
    @pytest.mark.parametrize(
        "name,account,owner",
        [("foo", "other", "bar"), ("tenant1::foo", "tenant1::other", "tenant1::bar")],
    )
    def test_bucket_of_another_account_is_left_alone_whatever_the_id(
        self, name, account, owner, state, eradicate, destroyed, check_mode
    ):
        array = _twins()
        array.bucket(name).account.id = ANOTHER_ID
        array.bucket(name).destroyed = destroyed
        before = (array.bucket(name).quota_limit, destroyed)
        module = _module(
            check_mode=check_mode,
            name=name,
            account=account,
            state=state,
            eradicate=eradicate,
            quota="3G",
        )
        _run(module, array)
        assert _refusal(module, state) == (
            "Bucket {0} belongs to Object Store Account {1}, not {2}.".format(
                name, owner, account
            )
        )
        assert array.writes == []
        after = array.bucket(name)
        assert (after.quota_limit, after.destroyed) == before

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("carried_id", [ANOTHER_ID, None])
    def test_realm_bucket_carrying_the_bare_name_of_its_account_is_managed(
        self, carried_id, check_mode
    ):
        array = _twins()
        array.bucket("tenant1::foo").account.name = "bar"
        array.bucket("tenant1::foo").account.id = carried_id
        module = _module(
            check_mode=check_mode,
            name="tenant1::foo",
            account="tenant1::bar",
            quota="3G",
        )
        _run(module, array)
        assert _changed(module) is True
        assert array.bucket("tenant1::foo").quota_limit == (
            GIB if check_mode else 3 * GIB
        )
        # the array-level bucket of the array-level account bar is not touched
        assert array.bucket("foo").quota_limit == 2 * GIB

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "state,eradicate", [("present", False), ("absent", False), ("absent", True)]
    )
    @pytest.mark.parametrize(
        "carried_id", ["id-of-account-tenant1::bar", ANOTHER_ID, None]
    )
    def test_realm_bucket_carrying_the_bare_name_of_another_account_is_left_alone(
        self, carried_id, state, eradicate, check_mode
    ):
        array = _twins()
        array.bucket("tenant1::foo").account.name = "bar"
        array.bucket("tenant1::foo").account.id = carried_id
        module = _module(
            check_mode=check_mode,
            name="tenant1::foo",
            account="tenant1::other",
            state=state,
            eradicate=eradicate,
            quota="3G",
        )
        _run(module, array)
        assert _refusal(module, state) == (
            "Bucket tenant1::foo belongs to Object Store Account bar, not "
            "tenant1::other."
        )
        assert array.writes == []
        after = array.bucket("tenant1::foo")
        assert (after.quota_limit, after.destroyed) == (GIB, False)

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_bucket_without_an_account_name_and_the_id_of_the_account_is_managed(
        self, check_mode
    ):
        array = _twins()
        array.bucket("foo").account.name = None
        module = _module(check_mode=check_mode, quota="3G")
        _run(module, array)
        assert _changed(module) is True
        assert array.bucket("foo").quota_limit == (2 * GIB if check_mode else 3 * GIB)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("state,eradicate", [("present", False), ("absent", True)])
    def test_bucket_without_an_account_name_and_another_id_is_left_alone(
        self, state, eradicate, check_mode
    ):
        array = _twins()
        array.bucket("foo").account.name = None
        module = _module(
            check_mode=check_mode,
            account="other",
            state=state,
            eradicate=eradicate,
            quota="3G",
        )
        _run(module, array)
        assert _refusal(module, state) == (
            "Bucket foo belongs to the Object Store Account with id "
            "id-of-account-bar, not to other, whose id is id-of-account-other."
        )
        assert array.writes == []
        assert array.bucket("foo").quota_limit == 2 * GIB

    @pytest.mark.parametrize("account", [" bar ", "BAR", " Bar"])
    def test_account_the_array_finds_under_another_spelling_is_the_owner(self, account):
        array = _twins()
        module = _module(account=account, quota="3G")
        _run(module, array)
        assert _changed(module) is True
        assert array.bucket("foo").quota_limit == 3 * GIB

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("state,eradicate,destroyed", PRESENT_ADDRESSED)
    @pytest.mark.parametrize("carried_id", ["id-of-account-bar", ANOTHER_ID])
    def test_account_found_in_a_realm_does_not_own_an_array_level_bucket(
        self, carried_id, state, eradicate, destroyed, check_mode
    ):
        array = _twins()
        array.bucket("foo").account.id = carried_id
        array.bucket("foo").destroyed = destroyed
        before = (array.bucket("foo").quota_limit, destroyed)
        # whatever the task calls the account, the array answers with the
        # account of the same leaf name in a realm
        array.client.get_object_store_accounts.side_effect = lambda **kwargs: _ok(
            [array.accounts["tenant1::bar"]]
        )
        module = _module(
            check_mode=check_mode,
            account="baz",
            state=state,
            eradicate=eradicate,
            quota="3G",
        )
        _run(module, array)
        assert _failure(module) == (
            "Bucket foo belongs to Object Store Account bar, not baz."
        )
        assert array.writes == []
        after = array.bucket("foo")
        assert (after.quota_limit, after.destroyed) == before

    @pytest.mark.parametrize(
        "name,account", [("foo", "bar"), ("tenant1::foo", "tenant1::bar")]
    )
    def test_bucket_carrying_the_id_of_its_account_is_managed(self, name, account):
        array = _twins()
        module = _module(name=name, account=account, quota="3G")
        _run(module, array)
        assert _changed(module) is True
        assert array.bucket(name).quota_limit == 3 * GIB
        again = _module(name=name, account=account, quota="3G")
        _run(again, array)
        assert _changed(again) is False


class TestNames:
    """A list of names or a pattern is not one bucket; blanks are ignored"""

    @staticmethod
    def _array(destroyed=False):
        # baz belongs to another account than foo and tenant1::foo
        array = _twins()
        array.buckets["baz"] = _bucket("baz", array.accounts["other"], quota=2 * GIB)
        for bucket in array.buckets.values():
            bucket.destroyed = destroyed
        return array

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("state,eradicate,destroyed", PRESENT_ADDRESSED)
    @pytest.mark.parametrize(
        "name,account",
        [
            ("foo,baz", "bar"),
            ("baz,foo", "bar"),
            ("tenant1::foo,baz", "tenant1::bar"),
            ("foo,foo", "bar"),
        ],
    )
    def test_list_of_bucket_names_is_refused(
        self, name, account, state, eradicate, destroyed, check_mode
    ):
        array = self._array(destroyed)
        module = _module(
            check_mode=check_mode,
            name=name,
            account=account,
            state=state,
            eradicate=eradicate,
            quota="3G",
        )
        _run(module, array)
        assert _failure(module) == (
            "Bucket {0} is a list of names: a comma separates names, and a task "
            "manages one bucket.".format(name)
        )
        # decided from the name: the array is not even asked
        assert array.client.mock_calls == []
        for bucket in array.buckets.values():
            assert bucket.destroyed is destroyed
            assert bucket.quota_limit in (GIB, 2 * GIB)

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_list_of_new_bucket_names_is_not_created(self, check_mode):
        array = _Array(accounts=[_account("bar")])
        module = _module(check_mode=check_mode, name="new1,new2")
        _run(module, array)
        assert "is a list of names" in _failure(module)
        assert array.client.mock_calls == []

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("state,eradicate,destroyed", PRESENT_ADDRESSED)
    @pytest.mark.parametrize(
        "name,account",
        [
            ("fo*", "bar"),
            ("*foo", "bar"),
            ("*", "bar"),
            ("*foo", "other"),
            ("tenant1::f*", "tenant1::bar"),
        ],
    )
    def test_pattern_as_bucket_name_is_refused(
        self, name, account, state, eradicate, destroyed, check_mode
    ):
        array = self._array(destroyed)
        module = _module(
            check_mode=check_mode,
            name=name,
            account=account,
            state=state,
            eradicate=eradicate,
            quota="3G",
        )
        _run(module, array)
        assert _failure(module) == (
            "Bucket {0} is a pattern: the array reads * as any characters, and a "
            "task manages one bucket.".format(name)
        )
        # decided from the name: the array is not even asked
        assert array.client.mock_calls == []
        for bucket in array.buckets.values():
            assert bucket.destroyed is destroyed
            assert bucket.quota_limit in (GIB, 2 * GIB)

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_pattern_as_new_bucket_name_is_not_created(self, check_mode):
        array = _Array(accounts=[_account("bar")])
        module = _module(check_mode=check_mode, name="new*")
        _run(module, array)
        assert "is a pattern" in _failure(module)
        assert array.client.mock_calls == []

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("state,eradicate,destroyed", PRESENT_ADDRESSED)
    @pytest.mark.parametrize(
        "name,account",
        [
            ("foo", "bar,other"),
            ("foo", "other,bar"),
            ("foo", "bar,"),
            ("foo", ",bar"),
            ("foo", "bar,bar"),
            ("tenant1::foo", "tenant1::bar,"),
        ],
    )
    def test_list_of_account_names_is_refused(
        self, name, account, state, eradicate, destroyed, check_mode
    ):
        # "bar," and ",bar" are read as the account bar, which owns the bucket
        array = self._array(destroyed)
        module = _module(
            check_mode=check_mode,
            name=name,
            account=account,
            state=state,
            eradicate=eradicate,
            quota="3G",
        )
        _run(module, array)
        assert _failure(module) == (
            "Object Store Account {0} is a list of names: a comma separates "
            "names, and a bucket belongs to one account.".format(account)
        )
        module.warn.assert_not_called()
        # decided from the name: the array is not even asked
        array.login.assert_not_called()
        assert array.client.mock_calls == []
        for bucket in array.buckets.values():
            assert bucket.destroyed is destroyed
            assert bucket.quota_limit in (GIB, 2 * GIB)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("state,eradicate,destroyed", PRESENT_ADDRESSED)
    @pytest.mark.parametrize(
        "name,account",
        [
            ("foo", "ba*"),
            ("foo", "*"),
            ("foo", "b*r"),
            ("baz", "oth*"),
            ("tenant1::foo", "tenant1::b*"),
        ],
    )
    def test_pattern_as_account_name_is_refused(
        self, name, account, state, eradicate, destroyed, check_mode
    ):
        # each pattern is read as the one account that owns the bucket
        array = self._array(destroyed)
        module = _module(
            check_mode=check_mode,
            name=name,
            account=account,
            state=state,
            eradicate=eradicate,
            quota="3G",
        )
        _run(module, array)
        assert _failure(module) == (
            "Object Store Account {0} is a pattern: the array reads * as any "
            "characters, and a bucket belongs to one account.".format(account)
        )
        module.warn.assert_not_called()
        array.login.assert_not_called()
        assert array.client.mock_calls == []
        for bucket in array.buckets.values():
            assert bucket.destroyed is destroyed
            assert bucket.quota_limit in (GIB, 2 * GIB)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("account", ["bar,", "bar*", "new*"])
    def test_bucket_of_an_account_list_or_pattern_is_not_created(
        self, account, check_mode
    ):
        array = _Array(accounts=[_account("bar")])
        module = _module(check_mode=check_mode, name="new", account=account)
        _run(module, array)
        assert "Object Store Account {0} is a ".format(account) in _failure(module)
        assert array.client.mock_calls == []

    @pytest.mark.parametrize(
        "name,account",
        [
            (" foo", "bar"),
            ("foo", " bar "),
            (" tenant1::foo", "tenant1::bar"),
            ("tenant1::foo ", " tenant1::bar"),
        ],
    )
    def test_blanks_around_a_name_are_ignored(self, name, account):
        array = self._array()
        module = _module(name=name, account=account, quota="3G")
        _run(module, array)
        assert _changed(module) is True
        assert array.bucket(name).quota_limit == 3 * GIB
        again = _module(name=name, account=account, quota="3G")
        _run(again, array)
        assert _changed(again) is False

    def test_blank_padded_account_of_another_bucket_is_still_refused(self):
        array = self._array()
        array.bucket("foo").account.id = None
        module = _module(name="foo", account=" other ", quota="3G")
        _run(module, array)
        assert _failure(module) == (
            "Bucket foo belongs to Object Store Account bar, not  other ."
        )
        assert array.writes == []

    def test_blank_padded_account_without_an_id_is_the_owner(self):
        array = self._array()
        array.bucket("foo").account.id = None
        module = _module(name="foo", account=" BAR ", quota="3G")
        _run(module, array)
        assert _changed(module) is True


# values that are the name of no bucket and of no account, and why
NO_NAMES = [
    ("{0},{1}", "pattern"),
    ("{1},{0}", "pattern"),
    ("{0},", "pattern"),
    (",{0}", "pattern"),
    ("{0}*", "pattern"),
    ("*", "pattern"),
    ("", "empty"),
    ("  ", "empty"),
    ("{0}\n{1}", "control"),
]


class TestAbsentNames:
    """state absent for a name that no bucket and no account has is no change.

    Such a bucket is not there. That is settled from the task alone, before
    the array is contacted, and nothing is removed: not the bucket a pattern
    or a list would be read as, and not the bucket of an account that a
    pattern for the account matches.
    """

    @staticmethod
    def _array(destroyed=False):
        # ba* matches the account bar alone, and fo* the bucket foo alone
        array = _twins()
        for bucket in array.buckets.values():
            bucket.destroyed = destroyed
        return array

    @staticmethod
    def _unchanged(module, array, warning, destroyed):
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once_with(warning)
        # decided from the task: no login, and the array is not even asked
        array.login.assert_not_called()
        assert array.client.mock_calls == []
        for bucket in array.buckets.values():
            assert bucket.destroyed is destroyed

    def test_module_runs_with_the_name_helpers_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        for helper in ("absent_unless_one_object_name", "one_object_name"):
            assert getattr(sys.modules[MOD], helper) is getattr(real_common, helper)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("state,eradicate,destroyed", ABSENT_ADDRESSED)
    @pytest.mark.parametrize("form,why", NO_NAMES)
    def test_name_of_no_bucket_ends_the_removal_unchanged(
        self, form, why, state, eradicate, destroyed, check_mode
    ):
        array = self._array(destroyed)
        name = form.format("foo", "tenant1::foo")
        module = _module(
            check_mode=check_mode, name=name, state=state, eradicate=eradicate
        )
        _run(module, array)
        self._unchanged(module, array, _no_name("name", name, why), destroyed)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("state,eradicate,destroyed", ABSENT_ADDRESSED)
    @pytest.mark.parametrize("form,why", NO_NAMES + [("ba*", "pattern")])
    def test_name_of_no_account_ends_the_removal_unchanged(
        self, form, why, state, eradicate, destroyed, check_mode
    ):
        # the bucket foo exists and belongs to bar, which bar, and ba* are
        # read as: it is not the bucket of an account of such a name
        array = self._array(destroyed)
        account = form.format("bar", "other")
        module = _module(
            check_mode=check_mode, account=account, state=state, eradicate=eradicate
        )
        _run(module, array)
        self._unchanged(module, array, _no_name("account", account, why), destroyed)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("state,eradicate,destroyed", ABSENT_ADDRESSED)
    @pytest.mark.parametrize(
        "name,account,option,value",
        [
            ("tenant1::", "tenant1::bar", "name", ""),
            ("tenant1:: ", "tenant1::bar", "name", " "),
            ("::foo", "bar", "realm of name", ""),
            (" ::tenant1::foo", "tenant1::bar", "realm of name", " "),
            ("tenant1::foo", "tenant1::", "account", ""),
            ("foo", "::bar", "realm of account", ""),
        ],
    )
    def test_name_with_an_empty_part_ends_the_removal_unchanged(
        self, name, account, option, value, state, eradicate, destroyed, check_mode
    ):
        array = self._array(destroyed)
        module = _module(
            check_mode=check_mode,
            name=name,
            account=account,
            state=state,
            eradicate=eradicate,
        )
        _run(module, array)
        self._unchanged(module, array, _no_name(option, value, "empty"), destroyed)

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_name_is_judged_before_the_account(self, check_mode):
        array = self._array()
        module = _module(
            check_mode=check_mode, name="fo*", account="ba*", state="absent"
        )
        _run(module, array)
        self._unchanged(module, array, _no_name("name", "fo*"), False)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "name,account", [("foo,baz", "bar"), ("fo*", "bar"), ("foo", "bar,other")]
    )
    def test_only_a_removing_task_is_settled_by_its_names(
        self, name, account, check_mode
    ):
        array = self._array()
        module = _module(check_mode=check_mode, name=name, account=account)
        _run(module, array)
        # state present is refused as it always was, each name in its own way
        _failure(module)
        module.warn.assert_not_called()
        assert array.writes == []

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("eradicate", [False, True])
    @pytest.mark.parametrize(
        "name,account,stored",
        [
            (" foo ", "bar", "foo"),
            ("FOO", " BAR ", "foo"),
            ("Tenant1::Foo", "TENANT1::bar", "tenant1::foo"),
        ],
    )
    def test_bucket_is_removed_under_the_name_the_array_returned(
        self, name, account, stored, eradicate, check_mode
    ):
        array = self._array()
        module = _module(
            check_mode=check_mode,
            name=name,
            account=account,
            state="absent",
            eradicate=eradicate,
        )
        _run(module, array)
        assert _changed(module) is True
        module.warn.assert_not_called()
        if check_mode:
            assert array.writes == []
            return
        kinds = ["PATCH", "DELETE"] if eradicate else ["PATCH"]
        assert [(kind, sent) for kind, sent, body in array.writes] == [
            (kind, stored) for kind in kinds
        ]
        if eradicate:
            assert stored not in array.buckets
        else:
            assert array.bucket(stored).destroyed is True

    @pytest.mark.parametrize("name", [" foo ", "FOO"])
    def test_destroyed_bucket_is_eradicated_under_the_name_the_array_returned(
        self, name
    ):
        array = self._array(destroyed=True)
        module = _module(name=name, state="absent", eradicate=True)
        _run(module, array)
        assert _changed(module) is True
        assert [(kind, sent) for kind, sent, body in array.writes] == [
            ("DELETE", "foo")
        ]

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("eradicate", [False, True])
    @pytest.mark.parametrize("name,account", [("new", "bar"), (" New ", " Bar ")])
    def test_missing_bucket_is_unchanged_without_a_warning(
        self, name, account, eradicate, check_mode
    ):
        array = self._array()
        module = _module(
            check_mode=check_mode,
            name=name,
            account=account,
            state="absent",
            eradicate=eradicate,
        )
        _run(module, array)
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_not_called()
        assert array.writes == []


class TestAbsentIgnoresSettings:
    """state absent does not check the options that describe a bucket"""

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("state,eradicate,destroyed", ABSENT_ADDRESSED)
    @pytest.mark.parametrize(
        "option,value", [("eradication_delay", 2), ("manual_eradication", True)]
    )
    def test_array_wide_eradication_settings_do_not_fail_a_removal(
        self, option, value, state, eradicate, destroyed, check_mode
    ):
        array = _twins()
        array.bucket("foo").destroyed = destroyed
        module = _module(
            check_mode=check_mode, state=state, eradicate=eradicate, **{option: value}
        )
        _run(module, array)
        assert _changed(module) is True
        if check_mode:
            assert array.writes == []
        elif eradicate:
            assert "foo" not in array.buckets
        else:
            assert array.bucket("foo").destroyed is True

    @pytest.mark.parametrize(
        "option,value", [("eradication_delay", 2), ("manual_eradication", True)]
    )
    def test_missing_bucket_with_such_a_setting_is_unchanged(self, option, value):
        array = _twins()
        module = _module(name="new", state="absent", **{option: value})
        _run(module, array)
        module.exit_json.assert_called_once_with(changed=False)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("destroyed", [False, True])
    @pytest.mark.parametrize(
        "option,value", [("eradication_delay", 2), ("manual_eradication", True)]
    )
    def test_the_settings_still_fail_state_present(
        self, option, value, destroyed, check_mode
    ):
        array = _twins()
        array.bucket("foo").destroyed = destroyed
        module = _module(check_mode=check_mode, **{option: value})
        _run(module, array)
        assert "read-only on a bucket" in _failure(module)
        assert array.client.mock_calls == []


class TestContextNotInFleet:
    """A context that names no array of the fleet fails every task as that"""

    @staticmethod
    def _message(context):
        return (
            "Array {0} named in context is not in the fleet. Error: Cannot find "
            "array in fleet".format(context)
        )

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("state,eradicate,destroyed", ADDRESSED)
    @pytest.mark.parametrize("name,account", [("foo", "bar"), ("new", "nope")])
    def test_account_read_refused_for_the_context(
        self, name, account, state, eradicate, destroyed, check_mode
    ):
        array = _twins()
        array.bucket("foo").destroyed = destroyed
        array.refuse["get_object_store_accounts"] = NOT_IN_FLEET
        array.refuse["get_buckets"] = NOT_IN_FLEET
        module = _module(
            check_mode=check_mode,
            name=name,
            account=account,
            state=state,
            eradicate=eradicate,
            context="Array9",
        )
        _run(module, array)
        assert _failure(module) == self._message("Array9")
        assert array.contexts == [["Array9"]]
        assert array.writes == []
        assert array.bucket("foo").destroyed is destroyed

    @pytest.mark.parametrize("state", ["present", "absent"])
    def test_bucket_read_refused_for_the_context(self, state):
        array = _twins()
        array.refuse["get_buckets"] = NOT_IN_FLEET
        module = _module(state=state, context="array9")
        _run(module, array)
        assert _failure(module) == self._message("array9")
        assert array.writes == []

    @pytest.mark.parametrize("state", ["present", "absent"])
    def test_any_other_refusal_keeps_its_message(self, state):
        array = _twins()
        array.refuse["get_object_store_accounts"] = NOT_PERMITTED
        module = _module(state=state, context="array9")
        _run(module, array)
        assert _failure(module) == (
            "Failed to get Object Store Account bar. Error: Operation not permitted."
        )

    @pytest.mark.parametrize("state", ["present", "absent"])
    def test_task_without_a_context_keeps_the_message_of_the_array(self, state):
        array = _twins()
        array.refuse["get_object_store_accounts"] = NOT_IN_FLEET
        module = _module(state=state)
        _run(module, array)
        assert _failure(module) == (
            "Failed to get Object Store Account bar. Error: Cannot find array in "
            "fleet"
        )


class TestReads:
    """A read the array refuses is reported, never taken for a missing object"""

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("state", ["present", "absent"])
    def test_refused_bucket_read_fails_with_the_array_message(self, state, check_mode):
        array = _twins()
        array.refuse["get_buckets"] = NOT_PERMITTED
        module = _module(check_mode=check_mode, state=state)
        _run(module, array)
        assert _failure(module) == (
            "Failed to get Object Store Bucket foo. Error: Operation not permitted."
        )
        assert array.writes == []

    def test_refused_account_read_fails_with_the_array_message(self):
        array = _twins()
        array.refuse["get_object_store_accounts"] = NOT_PERMITTED
        module = _module()
        _run(module, array)
        assert _failure(module) == (
            "Failed to get Object Store Account bar. Error: Operation not permitted."
        )
        assert array.writes == []

    def test_update_reads_the_bucket_once(self):
        array = _twins()
        module = _module(quota="3G")
        _run(module, array)
        assert _changed(module) is True
        assert array.client.get_buckets.call_count == 1

    def test_create_reads_the_account_once(self):
        array = _Array(accounts=[_account("bar")])
        module = _module()
        _run(module, array)
        assert _changed(module) is True
        assert array.client.get_object_store_accounts.call_count == 1


class TestRefusedCreate:
    """A create the array refuses fails with its message and sends nothing more"""

    @pytest.mark.parametrize("message", [OTHER_REALM, NO_REALM, QUOTA_RANGE])
    def test_refusal_is_reported_and_nothing_is_rolled_back(self, message):
        array = _Array(accounts=[_account("bar")])
        array.refuse["post_buckets"] = message
        module = _module()
        _run(module, array)
        assert _failure(module) == (
            "Object Store Bucket foo creation failed. Error: " + message
        )
        assert [kind for kind, name, body in array.writes] == ["POST"]

    def test_bucket_of_that_name_is_never_destroyed(self):
        # the bucket appears between the read and the create
        array = _twins()
        array.hidden.add("foo")
        array.refuse["post_buckets"] = OTHER_REALM
        module = _module()
        _run(module, array)
        assert OTHER_REALM in _failure(module)
        assert array.sent("PATCH") == [] and array.sent("DELETE") == []
        assert array.bucket("foo").destroyed is False

    def test_quota_the_array_refuses(self):
        array = _Array(accounts=[_account("bar")])
        module = _module(quota="0B")
        _run(module, array)
        assert _failure(module) == (
            "Object Store Bucket foo creation failed. Error: " + QUOTA_RANGE
        )
        assert array.buckets == {}

    def test_versioning_on_an_old_rest_version(self):
        array = _Array(accounts=[_account("bar")])
        module = _module(versioning="enabled")
        _run(module, array, api_version="2.4")
        assert _changed(module) is True
        assert array.sent("POST") == [{"account": {"name": "bar"}}]
        assert array.sent("PATCH") == [{"versioning": "enabled"}]
        assert array.bucket("foo").versioning == "enabled"


class TestCreateLimits:
    """Limits the task leaves out are left to the bucket defaults of the account"""

    @staticmethod
    def _array(account="bar"):
        # the account's own quota differs from its default for new buckets
        return _Array(
            accounts=[
                _account(
                    account,
                    quota=2 * GIB,
                    hard=True,
                    default_quota=GIB,
                    default_hard=False,
                )
            ]
        )

    @pytest.mark.parametrize(
        "name,account", [("foo", "bar"), ("tenant1::foo", "tenant1::bar")]
    )
    def test_no_limits_asked_for(self, name, account):
        array = self._array(account)
        module = _module(name=name, account=account)
        _run(module, array)
        assert _changed(module) is True
        assert array.sent("POST") == [
            {"account": {"name": account}, "bucket_type": "multi-site-writable"}
        ]
        assert array.bucket(name).quota_limit == GIB
        assert array.bucket(name).hard_limit_enabled is False

    def test_quota_only(self):
        array = self._array()
        module = _module(quota="3G")
        _run(module, array)
        assert _changed(module) is True
        assert array.sent("POST")[0] == {
            "account": {"name": "bar"},
            "bucket_type": "multi-site-writable",
            "quota_limit": str(3 * GIB),
        }
        assert array.bucket("foo").hard_limit_enabled is False

    @pytest.mark.parametrize("hard_limit", [True, False])
    def test_hard_limit_only(self, hard_limit):
        array = self._array()
        module = _module(hard_limit=hard_limit)
        _run(module, array)
        assert _changed(module) is True
        assert array.sent("POST")[0] == {
            "account": {"name": "bar"},
            "bucket_type": "multi-site-writable",
            "hard_limit_enabled": hard_limit,
        }
        assert array.bucket("foo").quota_limit == GIB

    @pytest.mark.parametrize("hard_limit", [None, True])
    def test_quota_zero_is_an_unlimited_bucket(self, hard_limit):
        array = self._array()
        module = _module(quota="0", hard_limit=hard_limit)
        _run(module, array)
        assert _changed(module) is True
        assert array.sent("POST")[0] == {
            "account": {"name": "bar"},
            "bucket_type": "multi-site-writable",
            "quota_limit": "",
            "hard_limit_enabled": False,
        }
        assert array.bucket("foo").quota_limit is None
        # and the same task finds nothing to change afterwards
        again = _module(quota="0", hard_limit=hard_limit)
        _run(again, array)
        assert _changed(again) is False


class TestCreate:
    """Creating a bucket"""

    def test_check_mode_sends_nothing(self):
        array = _Array(accounts=[_account("bar")])
        module = _module(check_mode=True, quota="1G", versioning="enabled")
        _run(module, array)
        assert _changed(module) is True
        assert array.writes == []

    def test_create_then_unchanged(self):
        array = _Array(accounts=[_account("bar")])
        module = _module(quota="1G", hard_limit=True)
        _run(module, array)
        assert _changed(module) is True
        assert array.sent("POST") == [
            {
                "account": {"name": "bar"},
                "bucket_type": "multi-site-writable",
                "quota_limit": str(GIB),
                "hard_limit_enabled": True,
            }
        ]
        writes = len(array.writes)
        again = _module(quota="1G", hard_limit=True)
        _run(again, array)
        assert _changed(again) is False
        assert len(array.writes) == writes

    def test_realm_bucket_next_to_an_array_level_namesake(self):
        array = _twins()
        del array.buckets["tenant1::foo"]
        module = _module(name="tenant1::foo", account="tenant1::bar", quota="1G")
        _run(module, array)
        assert _changed(module) is True
        assert array.bucket("tenant1::foo").account.name == "tenant1::bar"
        assert array.bucket("foo").quota_limit == 2 * GIB

    def test_versioning_and_object_lock(self):
        array = _Array(accounts=[_account("bar")])
        module = _module(
            versioning="enabled",
            object_lock_enabled=True,
            retention_mode="governance",
            default_retention="7d",
        )
        _run(module, array)
        assert _changed(module) is True
        assert array.sent("PATCH") == [
            {
                "retention_lock": "unlocked",
                "object_lock_config": {
                    "default_retention_mode": "governance",
                    "enabled": True,
                    "freeze_locked_objects": False,
                    "default_retention": str(7 * 86400000),
                },
                "versioning": "enabled",
            }
        ]
        bucket = array.bucket("foo")
        assert bucket.versioning == "enabled"
        assert bucket.object_lock_config.default_retention == 7 * 86400000

    def test_public_bucket(self):
        array = _Array(accounts=[_account("bar")])
        module = _module(block_new_public_policies=False, block_public_access=False)
        _run(module, array)
        assert _changed(module) is True
        assert array.sent("POST policy") == [{"name": "foo"}]
        assert array.sent("POST rule")[0]["resources"] == ["foo/*"]
        assert array.bucket("foo").public_access_config.block_public_access is False

    def test_eradication_mode(self):
        array = _Array(accounts=[_account("bar")])
        module = _module(eradication_mode="retention-based")
        _run(module, array)
        assert _changed(module) is True
        assert array.bucket("foo").eradication_config.eradication_mode == (
            "retention-based"
        )

    def test_refused_setting_after_the_create_is_reported(self):
        # every change of the bucket is refused, the one that destroys the
        # new bucket again as well: the failure says that it is left
        array = _Array(accounts=[_account("bar")])
        array.refuse["patch_buckets"] = NOT_PERMITTED
        module = _module()
        _run(module, array)
        assert _failure(module) == (
            "Object Store Bucket foo creation update failed. Error: "
            + NOT_PERMITTED
            + NEW_LEFT
            + NOT_PERMITTED
        )
        assert module.fail_json.call_args[1]["changed"] is True
        assert array.bucket("foo").destroyed is False

    @pytest.mark.parametrize(
        "api_version,body",
        [
            (
                "2.12",
                {"account": {"name": "bar"}, "bucket_type": "multi-site-writable"},
            ),
            ("2.8", {"account": {"name": "bar"}, "bucket_type": "classic"}),
            ("2.7", {"account": {"name": "bar"}, "bucket_type": "classic"}),
        ],
    )
    def test_default_mode_by_rest_version(self, api_version, body):
        array = _Array(accounts=[_account("bar")])
        module = _module()
        _run(module, array, api_version=api_version)
        assert _changed(module) is True
        assert array.sent("POST") == [body]

    def test_fleet_member_sends_its_context(self):
        array = _Array(accounts=[_account("bar")], fleet="array1")
        module = _module(quota="1G")
        _run(module, array)
        assert _changed(module) is True
        assert array.contexts and set(map(tuple, array.contexts)) == {("array1",)}

    def test_context_is_not_sent_below_its_rest_version(self):
        """The array names itself: the bucket is created on it, as asked."""
        array = _Array(accounts=[_account("bar")])
        module = _module(context="array1")
        _run(module, array, api_version="2.16")
        assert _changed(module) is True
        assert set(array.contexts) == {None}


class TestUpdate:
    """Changing an existing bucket"""

    @pytest.mark.parametrize(
        "current,asked,result",
        [
            ("none", "enabled", "enabled"),
            ("none", "suspended", "suspended"),
            ("none", "absent", None),
            ("enabled", "suspended", "suspended"),
            ("enabled", "absent", "suspended"),
            ("enabled", "enabled", None),
            ("suspended", "absent", None),
            ("enabled", None, None),
        ],
    )
    def test_versioning(self, current, asked, result):
        array = _twins()
        array.bucket("foo").versioning = current
        module = _module(versioning=asked)
        _run(module, array)
        assert _changed(module) is (result is not None)
        assert array.sent("PATCH") == ([{"versioning": result}] if result else [])

    def test_quota_and_hard_limit(self):
        array = _twins()
        module = _module(quota="3G", hard_limit=True)
        _run(module, array)
        assert _changed(module) is True
        assert array.sent("PATCH") == [
            {"quota_limit": str(3 * GIB), "hard_limit_enabled": True}
        ]
        again = _module(quota="3G", hard_limit=True)
        _run(again, array)
        assert _changed(again) is False
        # the namesake in the realm keeps its quota
        assert array.bucket("tenant1::foo").quota_limit == GIB

    def test_quota_zero_removes_the_limit(self):
        array = _twins()
        module = _module(quota="0")
        _run(module, array)
        assert _changed(module) is True
        assert array.sent("PATCH") == [{"quota_limit": "", "hard_limit_enabled": False}]
        again = _module(quota="0")
        _run(again, array)
        assert _changed(again) is False

    def test_realm_bucket(self):
        array = _twins()
        module = _module(name="tenant1::foo", account="tenant1::bar", quota="3G")
        _run(module, array)
        assert _changed(module) is True
        assert array.bucket("tenant1::foo").quota_limit == 3 * GIB
        assert array.bucket("foo").quota_limit == 2 * GIB

    @pytest.mark.parametrize(
        "name,account",
        [
            ("FOO", "BAR"),
            ("TENANT1::foo", "tenant1::BAR"),
            ("tenant1::FOO", "Tenant1::bar"),
        ],
    )
    def test_names_in_another_case_are_the_same_objects(self, name, account):
        array = _twins()
        module = _module(name=name, account=account, quota="3G")
        _run(module, array)
        assert _changed(module) is True
        assert array.bucket(name).quota_limit == 3 * GIB

    def test_public_access_blocks(self):
        array = _twins()
        module = _module(block_public_access=False)
        _run(module, array)
        assert _changed(module) is True
        assert array.sent("PATCH") == [
            {
                "public_access_config": {
                    "block_new_public_policies": True,
                    "block_public_access": False,
                }
            }
        ]
        again = _module(block_public_access=False)
        _run(again, array)
        assert _changed(again) is False

    def test_eradication_mode(self):
        array = _twins()
        module = _module(eradication_mode="retention-based")
        _run(module, array)
        assert _changed(module) is True
        assert array.sent("PATCH") == [
            {"eradication_config": {"eradication_mode": "retention-based"}}
        ]
        again = _module(eradication_mode="retention-based")
        _run(again, array)
        assert _changed(again) is False

    def test_object_lock_and_retention_lock(self):
        array = _twins()
        params = dict(
            object_lock_enabled=True,
            retention_mode="governance",
            default_retention="2",
            retention_lock="ratcheted",
        )
        module = _module(**params)
        _run(module, array)
        assert _changed(module) is True
        assert array.sent("PATCH") == [
            {
                "object_lock_config": {
                    "enabled": True,
                    "default_retention_mode": "governance",
                    "default_retention": str(2 * 86400000),
                }
            },
            {"retention_lock": "ratcheted"},
        ]
        again = _module(**params)
        _run(again, array)
        assert _changed(again) is False

    def test_check_mode_sends_nothing(self):
        array = _twins()
        module = _module(
            check_mode=True,
            quota="3G",
            versioning="enabled",
            block_public_access=False,
            eradication_mode="retention-based",
            object_lock_enabled=True,
        )
        _run(module, array)
        assert _changed(module) is True
        assert array.writes == []

    def test_nothing_asked_changes_nothing(self):
        array = _twins()
        module = _module()
        _run(module, array)
        assert _changed(module) is False
        assert array.writes == []

    def test_bucket_type_cannot_be_changed(self):
        array = _twins()
        module = _module(mode="classic")
        _run(module, array)
        assert _changed(module) is False
        module.warn.assert_called_once_with("Changing bucket type is not permitted.")

    @pytest.mark.parametrize(
        "params,message",
        [
            ({"versioning": "enabled"}, "versioning change failed"),
            ({"quota": "3G"}, "Failed to update quota settings"),
            ({"block_public_access": False}, "Failed to update Public Access config"),
            ({"eradication_mode": "retention-based"}, "Failed to update Eradication"),
            ({"object_lock_enabled": True}, "Failed to update object lock config"),
            ({"retention_lock": "ratcheted"}, "Failed to set retention_lock"),
        ],
    )
    def test_refused_change_is_reported(self, params, message):
        array = _twins()
        array.refuse["patch_buckets"] = NOT_PERMITTED
        module = _module(**params)
        _run(module, array)
        failure = _failure(module)
        assert message in failure and failure.endswith("Error: " + NOT_PERMITTED)


def _hard_limit_refused(name):
    return (
        "Bucket {0} cannot have hard_limit set to true while its quota is "
        "unlimited. Set quota as well, or set hard_limit to false.".format(name)
    )


class TestHardLimitWithoutQuota:
    """A hard limit needs a quota: the array refuses it on an unlimited bucket"""

    @staticmethod
    def _array():
        """A bucket without a quota at array level and its namesake in a realm"""
        array_account = _account("bar")
        realm_account = _account("tenant1::bar")
        return _Array(
            accounts=[array_account, realm_account],
            buckets=[
                _bucket("foo", array_account),
                _bucket("tenant1::foo", realm_account),
            ],
        )

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("quota", [None, ""])
    @pytest.mark.parametrize(
        "name,account",
        [("foo", "bar"), ("tenant1::foo", "tenant1::bar"), ("FOO", "BAR")],
    )
    def test_hard_limit_alone_is_refused(self, name, account, quota, check_mode):
        array = self._array()
        module = _module(
            check_mode=check_mode,
            name=name,
            account=account,
            quota=quota,
            hard_limit=True,
        )
        _run(module, array)
        assert _failure(module) == _hard_limit_refused(name)
        assert array.writes == []

    def test_every_run_is_refused_alike(self):
        array = self._array()
        for unused_run in range(3):
            module = _module(hard_limit=True)
            _run(module, array)
            assert _failure(module) == _hard_limit_refused("foo")
        assert array.writes == []
        assert array.bucket("foo").hard_limit_enabled is False

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_nothing_else_of_the_task_is_changed(self, check_mode):
        array = self._array()
        module = _module(
            check_mode=check_mode,
            hard_limit=True,
            versioning="enabled",
            block_public_access=False,
            eradication_mode="retention-based",
            object_lock_enabled=True,
            retention_lock="ratcheted",
        )
        _run(module, array)
        assert _failure(module) == _hard_limit_refused("foo")
        assert array.writes == []
        assert array.bucket("foo").versioning == "none"

    def test_quota_in_the_same_task(self):
        array = self._array()
        module = _module(check_mode=True, quota="3G", hard_limit=True)
        _run(module, array)
        assert _changed(module) is True
        assert array.writes == []
        module = _module(quota="3G", hard_limit=True)
        _run(module, array)
        assert _changed(module) is True
        assert array.sent("PATCH") == [
            {"quota_limit": str(3 * GIB), "hard_limit_enabled": True}
        ]
        again = _module(quota="3G", hard_limit=True)
        _run(again, array)
        assert _changed(again) is False
        # the bucket has a quota now, so the hard limit alone is enough
        alone = _module(hard_limit=True)
        _run(alone, array)
        assert _changed(alone) is False
        assert len(array.writes) == 1

    def test_bucket_with_a_quota_takes_the_hard_limit_alone(self):
        array = self._array()
        array.bucket("foo").quota_limit = 2 * GIB
        module = _module(check_mode=True, hard_limit=True)
        _run(module, array)
        assert _changed(module) is True
        assert array.writes == []
        module = _module(hard_limit=True)
        _run(module, array)
        assert _changed(module) is True
        assert array.sent("PATCH") == [
            {"quota_limit": str(2 * GIB), "hard_limit_enabled": True}
        ]
        again = _module(hard_limit=True)
        _run(again, array)
        assert _changed(again) is False
        assert len(array.writes) == 1

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("hard_limit", [None, False])
    def test_no_hard_limit_asked_for_changes_nothing(self, hard_limit, check_mode):
        array = self._array()
        module = _module(check_mode=check_mode, hard_limit=hard_limit)
        _run(module, array)
        assert _changed(module) is False
        assert array.writes == []

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_quota_zero_switches_the_hard_limit_off(self, check_mode):
        # an unlimited bucket is asked for, so hard_limit plays no part
        array = self._array()
        module = _module(check_mode=check_mode, quota="0", hard_limit=True)
        _run(module, array)
        assert _changed(module) is False
        assert array.writes == []

    def test_quota_zero_on_a_bucket_with_a_hard_limit(self):
        array = self._array()
        array.bucket("foo").quota_limit = 2 * GIB
        array.bucket("foo").hard_limit_enabled = True
        module = _module(quota="0", hard_limit=True)
        _run(module, array)
        assert _changed(module) is True
        assert array.sent("PATCH") == [{"quota_limit": "", "hard_limit_enabled": False}]
        again = _module(quota="0", hard_limit=True)
        _run(again, array)
        assert _changed(again) is False

    @pytest.mark.parametrize("eradicate", [False, True])
    def test_state_absent_does_not_look_at_the_hard_limit(self, eradicate):
        array = self._array()
        module = _module(state="absent", eradicate=eradicate, hard_limit=True)
        _run(module, array)
        assert _changed(module) is True
        if eradicate:
            assert "foo" not in array.buckets
        else:
            assert array.bucket("foo").destroyed is True

    def test_destroyed_bucket_is_recovered(self):
        # a recovery changes no setting of the bucket, so nothing is refused
        array = self._array()
        array.bucket("foo").destroyed = True
        module = _module(hard_limit=True)
        _run(module, array)
        assert _changed(module) is True
        assert array.sent("PATCH") == [{"destroyed": False}]

    def test_rest_version_without_quotas(self):
        array = self._array()
        module = _module(hard_limit=True)
        _run(module, array, api_version="2.7")
        assert _changed(module) is False
        assert array.writes == []


def _new_hard_limit_refused(name, account):
    return (
        "Bucket {0} cannot be created with hard_limit set to true while its "
        "quota is unlimited: Object Store Account {1} has no default bucket "
        "quota. Set quota as well, or set hard_limit to false.".format(name, account)
    )


class TestNewBucketHardLimit:
    """A new bucket with a hard limit needs a quota: its own or the default"""

    @staticmethod
    def _array(**defaults):
        """An account at array level and its namesake in a realm, no buckets"""
        return _Array(
            accounts=[_account("bar", **defaults), _account("tenant1::bar", **defaults)]
        )

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("quota", [None, ""])
    @pytest.mark.parametrize(
        "name,account",
        [("foo", "bar"), ("tenant1::foo", "tenant1::bar"), ("FOO", "BAR")],
    )
    def test_no_quota_and_no_default_quota_is_refused(
        self, name, account, quota, check_mode
    ):
        array = self._array()
        module = _module(
            check_mode=check_mode,
            name=name,
            account=account,
            quota=quota,
            hard_limit=True,
        )
        _run(module, array)
        assert _failure(module) == _new_hard_limit_refused(name, account)
        assert array.writes == []
        assert array.buckets == {}

    def test_every_run_is_refused_alike(self):
        array = self._array()
        for check_mode in (True, False, True, False):
            module = _module(check_mode=check_mode, hard_limit=True)
            _run(module, array)
            assert _failure(module) == _new_hard_limit_refused("foo", "bar")
        assert array.writes == []
        assert array.buckets == {}

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_nothing_else_of_the_task_is_sent(self, check_mode):
        array = self._array()
        module = _module(
            check_mode=check_mode,
            hard_limit=True,
            versioning="enabled",
            block_public_access=False,
            eradication_mode="retention-based",
        )
        _run(module, array)
        assert _failure(module) == _new_hard_limit_refused("foo", "bar")
        assert array.writes == []

    @pytest.mark.parametrize(
        "name,account", [("foo", "bar"), ("tenant1::foo", "tenant1::bar")]
    )
    def test_default_quota_of_the_account_is_enough(self, name, account):
        array = self._array(default_quota=GIB)
        module = _module(check_mode=True, name=name, account=account, hard_limit=True)
        _run(module, array)
        assert _changed(module) is True
        assert array.writes == []
        module = _module(name=name, account=account, hard_limit=True)
        _run(module, array)
        assert _changed(module) is True
        assert array.sent("POST") == [
            {
                "account": {"name": account},
                "bucket_type": "multi-site-writable",
                "hard_limit_enabled": True,
            }
        ]
        assert array.bucket(name).quota_limit == GIB
        assert array.bucket(name).hard_limit_enabled is True
        again = _module(name=name, account=account, hard_limit=True)
        _run(again, array)
        assert _changed(again) is False

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_quota_in_the_same_task(self, check_mode):
        array = self._array()
        module = _module(check_mode=check_mode, quota="1G", hard_limit=True)
        _run(module, array)
        assert _changed(module) is True
        if check_mode:
            assert array.writes == []
        else:
            assert array.bucket("foo").quota_limit == GIB
            assert array.bucket("foo").hard_limit_enabled is True

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_quota_zero_is_an_unlimited_bucket(self, check_mode):
        # an unlimited bucket is asked for, so hard_limit plays no part
        array = self._array()
        module = _module(check_mode=check_mode, quota="0", hard_limit=True)
        _run(module, array)
        assert _changed(module) is True
        if check_mode:
            assert array.writes == []
        else:
            assert array.sent("POST")[0] == {
                "account": {"name": "bar"},
                "bucket_type": "multi-site-writable",
                "quota_limit": "",
                "hard_limit_enabled": False,
            }
            assert array.bucket("foo").hard_limit_enabled is False

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("hard_limit", [None, False])
    def test_no_hard_limit_asked_for(self, hard_limit, check_mode):
        array = self._array()
        module = _module(check_mode=check_mode, hard_limit=hard_limit)
        _run(module, array)
        assert _changed(module) is True
        assert ("foo" in array.buckets) is not check_mode

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_state_absent_does_not_look_at_the_hard_limit(self, check_mode):
        array = self._array()
        module = _module(check_mode=check_mode, state="absent", hard_limit=True)
        _run(module, array)
        assert _changed(module) is False
        assert array.writes == []

    def test_account_without_bucket_defaults_is_left_to_the_array(self):
        # nothing says that the new bucket would be unlimited
        account = _account("bar")
        del account.bucket_defaults
        array = _Array(accounts=[account])
        array.refuse["post_buckets"] = HARD_NO_QUOTA
        module = _module(check_mode=True, hard_limit=True)
        _run(module, array)
        assert _changed(module) is True
        assert array.writes == []
        module = _module(hard_limit=True)
        _run(module, array)
        assert _failure(module) == (
            "Object Store Bucket foo creation failed. Error: " + HARD_NO_QUOTA
        )
        assert [kind for kind, name, body in array.writes] == ["POST"]
        assert array.buckets == {}

    def test_refusal_of_the_array_is_reported(self):
        # the default bucket quota is removed between the read and the create
        array = self._array(default_quota=GIB)
        array.refuse["post_buckets"] = HARD_NO_QUOTA
        module = _module(hard_limit=True)
        _run(module, array)
        assert _failure(module) == (
            "Object Store Bucket foo creation failed. Error: " + HARD_NO_QUOTA
        )
        assert array.buckets == {}

    def test_rest_version_without_quotas(self):
        # no limits are sent there, so there is nothing to refuse
        array = self._array()
        module = _module(hard_limit=True)
        _run(module, array, api_version="2.7")
        assert _changed(module) is True
        assert array.sent("POST") == [
            {"account": {"name": "bar"}, "bucket_type": "classic"}
        ]
        assert array.bucket("foo").hard_limit_enabled is False


class TestDeleteRecover:
    """Destroying, eradicating and recovering a bucket"""

    @pytest.mark.parametrize(
        "name,account", [("foo", "bar"), ("tenant1::foo", "tenant1::bar")]
    )
    def test_destroy_recover_eradicate(self, name, account):
        array = _twins()
        twin = "foo" if name != "foo" else "tenant1::foo"

        module = _module(name=name, account=account, state="absent")
        _run(module, array)
        assert _changed(module) is True
        assert array.bucket(name).destroyed is True
        again = _module(name=name, account=account, state="absent")
        _run(again, array)
        assert _changed(again) is False

        module = _module(name=name, account=account)
        _run(module, array)
        assert _changed(module) is True
        assert array.bucket(name).destroyed is False

        module = _module(name=name, account=account, state="absent", eradicate=True)
        _run(module, array)
        assert _changed(module) is True
        assert name not in array.buckets
        again = _module(name=name, account=account, state="absent", eradicate=True)
        _run(again, array)
        assert _changed(again) is False

        assert array.bucket(twin).destroyed is False

    def test_eradicate_a_destroyed_bucket(self):
        array = _twins()
        array.bucket("foo").destroyed = True
        module = _module(state="absent", eradicate=True)
        _run(module, array)
        assert _changed(module) is True
        assert [kind for kind, name, body in array.writes] == ["DELETE"]

    @pytest.mark.parametrize(
        "state,eradicate,destroyed", [s for s in ADDRESSED if s[0] != "present" or s[2]]
    )
    def test_check_mode_sends_nothing(self, state, eradicate, destroyed):
        array = _twins()
        array.bucket("foo").destroyed = destroyed
        module = _module(check_mode=True, state=state, eradicate=eradicate)
        _run(module, array)
        assert _changed(module) is True
        assert array.writes == []

    def test_missing_bucket_is_absent(self):
        array = _Array(accounts=[_account("bar")])
        module = _module(state="absent", eradicate=True)
        _run(module, array)
        assert _changed(module) is False
        assert array.writes == []

    @pytest.mark.parametrize(
        "state,eradicate,destroyed,method,message",
        [
            ("absent", False, False, "patch_buckets", "Deletion for bucket foo failed"),
            (
                "absent",
                True,
                False,
                "delete_buckets",
                "Eradication for bucket foo failed",
            ),
            ("absent", True, True, "delete_buckets", "Bucket foo eradication failed"),
            ("present", False, True, "patch_buckets", "Bucket foo Recovery failed"),
        ],
    )
    def test_refusal_is_reported(self, state, eradicate, destroyed, method, message):
        array = _twins()
        array.bucket("foo").destroyed = destroyed
        array.refuse[method] = NOT_PERMITTED
        module = _module(state=state, eradicate=eradicate)
        _run(module, array)
        failure = _failure(module)
        assert message in failure and failure.endswith("Error: " + NOT_PERMITTED)


class TestArguments:
    """Requests that are refused before anything is sent"""

    def test_sdk_is_required(self):
        module = _module()
        _run(module, _twins(), has_sdk=False)
        assert _failure(module) == "py-pure-client sdk is required"

    @pytest.mark.parametrize(
        "option,value", [("eradication_delay", 2), ("manual_eradication", True)]
    )
    def test_array_wide_eradication_settings(self, option, value):
        array = _twins()
        module = _module(**{option: value})
        _run(module, array)
        assert "read-only on a bucket" in _failure(module)
        assert array.client.mock_calls == []

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "name,account",
        [
            ("foo", "nope"),
            ("new", "nope"),
            ("tenant1::foo", "tenant1::nope"),
            ("tenant2::new", "tenant2::nope"),
        ],
    )
    def test_missing_account(self, name, account, check_mode):
        array = _twins()
        module = _module(check_mode=check_mode, name=name, account=account)
        _run(module, array)
        assert _failure(module) == (
            "Object Store Account {0} does not exist.".format(account)
        )
        # nothing can be created in it, so the bucket is not even read
        assert array.client.get_buckets.call_count == 0
        assert array.writes == []

    def test_quota_above_the_maximum(self):
        array = _twins()
        module = _module(quota="9000P")
        _run(module, array)
        assert _failure(module) == "Quota must not exceed 9.22 exabytes"
        assert array.writes == []

    def test_eradicate_needs_state_absent(self):
        array = _twins()
        module = _module(eradicate=True)
        _run(module, array)
        assert _changed(module) is False
        module.warn.assert_called_once_with(
            "Eradicate flag ignored without state=absent"
        )


# text that is neither 0 nor a whole number followed by one unit
NOT_A_SIZE = [
    "10",
    "00",
    "1.5G",
    "10GB",
    "10 G",
    " 10G",
    "10G ",
    "G",
    "ten",
    "-1G",
    "+1G",
    "0.0",
    "10X",
]


def _not_a_size(quota):
    return (
        'Quota "{0}" is not a size. Use a whole number followed directly by one '
        "unit letter (B, K, M, G, T or P), for example 500B, 10G or 2T, or 0 for "
        "an unlimited bucket.".format(quota)
    )


# every form of a size, with the number of bytes it stands for
SIZES = [
    ("1B", 1),
    ("500B", 500),
    ("500b", 500),
    ("10K", 10240),
    ("10k", 10240),
    ("10M", 10485760),
    ("10m", 10485760),
    ("10G", 10737418240),
    ("10g", 10737418240),
    ("010G", 10737418240),
    ("10T", 10995116277760),
    ("10t", 10995116277760),
    ("10P", 11258999068426240),
    ("10p", 11258999068426240),
    ("8191P", 9222246136947933184),
    ("9223372036854775807B", 9223372036854775807),
]


class TestQuotaText:
    """A quota that is not a size is refused instead of being read as 0"""

    @pytest.mark.parametrize(
        "quota", [None, "", "0", "1B", "10G", "10g", "500k", "3M", "2T", "8191P"]
    )
    def test_size_is_accepted(self, quota):
        module = _module(quota=quota)
        with patch(MOD + ".human_to_bytes", side_effect=_human_to_bytes):
            _check_quota(module)
        module.fail_json.assert_not_called()

    @pytest.mark.parametrize("quota", NOT_A_SIZE)
    def test_text_that_is_not_a_size_is_refused(self, quota):
        module = _module(quota=quota)
        with patch(MOD + ".human_to_bytes", side_effect=_human_to_bytes):
            with pytest.raises(SystemExit):
                _check_quota(module)
        assert module.fail_json.call_args[1]["msg"] == _not_a_size(quota)

    @pytest.mark.parametrize("quota", ["8192P", "9000P", "9223372036854775808B"])
    def test_size_above_the_maximum_is_refused(self, quota):
        module = _module(quota=quota)
        with patch(MOD + ".human_to_bytes", side_effect=_human_to_bytes):
            with pytest.raises(SystemExit):
                _check_quota(module)
        assert module.fail_json.call_args[1]["msg"] == (
            "Quota must not exceed 9.22 exabytes"
        )

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("hard_limit", [None, True])
    @pytest.mark.parametrize(
        "name,account,limit",
        [("foo", "bar", 2 * GIB), ("tenant1::foo", "tenant1::bar", GIB)],
    )
    @pytest.mark.parametrize("quota", NOT_A_SIZE)
    def test_quota_of_an_existing_bucket_is_kept(
        self, quota, name, account, limit, hard_limit, check_mode
    ):
        array = _twins()
        array.bucket(name).hard_limit_enabled = True
        module = _module(
            check_mode=check_mode,
            name=name,
            account=account,
            quota=quota,
            hard_limit=hard_limit,
        )
        _run(module, array)
        assert _failure(module) == _not_a_size(quota)
        # decided from the text: the array is not even asked
        assert array.client.mock_calls == []
        assert array.bucket(name).quota_limit == limit
        assert array.bucket(name).hard_limit_enabled is True

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "name,account", [("new", "bar"), ("tenant1::new", "tenant1::bar")]
    )
    @pytest.mark.parametrize("quota", ["10", "10GB", "1.5G"])
    def test_bucket_is_not_created(self, quota, name, account, check_mode):
        array = _twins()
        module = _module(check_mode=check_mode, name=name, account=account, quota=quota)
        _run(module, array)
        assert _failure(module) == _not_a_size(quota)
        assert array.client.mock_calls == []
        assert name not in array.buckets

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("destroyed", [False, True])
    @pytest.mark.parametrize("quota", ["10", "10GB", " "])
    def test_text_is_refused_with_state_present(self, quota, destroyed, check_mode):
        # also for a destroyed bucket, which state present would recover
        array = _twins()
        array.bucket("foo").destroyed = destroyed
        module = _module(check_mode=check_mode, quota=quota)
        _run(module, array)
        assert _failure(module) == _not_a_size(quota)
        assert array.client.mock_calls == []
        assert array.bucket("foo").destroyed is destroyed

    @pytest.mark.parametrize("quota", NOT_A_SIZE + ["9000P"])
    def test_state_absent_does_not_read_the_quota(self, quota):
        module = _module(state="absent", quota=quota)
        with patch(MOD + ".human_to_bytes", side_effect=_human_to_bytes) as convert:
            _check_quota(module)
        module.fail_json.assert_not_called()
        convert.assert_not_called()

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "eradicate,destroyed,changed,verbs",
        [
            (False, False, True, ["PATCH"]),
            (True, False, True, ["PATCH", "DELETE"]),
            (False, True, False, []),
            (True, True, True, ["DELETE"]),
        ],
    )
    @pytest.mark.parametrize(
        "name,account", [("foo", "bar"), ("tenant1::foo", "tenant1::bar")]
    )
    @pytest.mark.parametrize("quota", ["10", "10GB", "1.5G", " ", "9000P"])
    def test_state_absent_removes_the_bucket_whatever_the_quota(
        self, quota, name, account, eradicate, destroyed, changed, verbs, check_mode
    ):
        array = _twins()
        array.bucket(name).destroyed = destroyed
        module = _module(
            check_mode=check_mode,
            name=name,
            account=account,
            state="absent",
            eradicate=eradicate,
            quota=quota,
        )
        _run(module, array)
        assert _changed(module) is changed
        assert [write[0] for write in array.writes] == ([] if check_mode else verbs)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("quota", ["10", "10GB", "9000P"])
    def test_state_absent_without_the_account_whatever_the_quota(
        self, quota, check_mode
    ):
        array = _twins()
        module = _module(
            check_mode=check_mode,
            name="new",
            account="nope",
            state="absent",
            quota=quota,
        )
        _run(module, array)
        assert _changed(module) is False
        assert module.exit_json.call_args[1]["msg"] == _no_account("nope", "new")
        assert array.writes == []

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_size_above_the_maximum_is_decided_before_the_array_is_asked(
        self, check_mode
    ):
        array = _twins()
        module = _module(check_mode=check_mode, account="nope", quota="9000P")
        _run(module, array)
        assert _failure(module) == "Quota must not exceed 9.22 exabytes"
        assert array.client.mock_calls == []

    @pytest.mark.parametrize("quota,limit", [("3g", 3 * GIB), ("1024m", GIB)])
    def test_unit_in_lower_case_is_a_size(self, quota, limit):
        array = _twins()
        module = _module(quota=quota)
        _run(module, array)
        assert _changed(module) is True
        assert array.bucket("foo").quota_limit == limit
        again = _module(quota=quota)
        _run(again, array)
        assert _changed(again) is False

    @pytest.mark.parametrize("quota,limit", SIZES)
    def test_every_form_of_a_size_keeps_its_number_of_bytes(self, quota, limit):
        # the helper of the collection itself, not the stand-in of these tests
        assert real_human_to_bytes(quota) == limit
        module = _module(quota=quota)
        with patch(MOD + ".human_to_bytes", side_effect=real_human_to_bytes):
            _check_quota(module)
        module.fail_json.assert_not_called()

    @pytest.mark.parametrize("quota", NOT_A_SIZE + ["1024", "10Gb", " ", "0 ", "10G\n"])
    def test_refused_text_is_what_the_helper_reads_as_zero(self, quota):
        # nothing that stands for a number of bytes is refused
        assert real_human_to_bytes(quota) == 0
        module = _module(quota=quota)
        with patch(MOD + ".human_to_bytes", side_effect=real_human_to_bytes):
            with pytest.raises(SystemExit):
                _check_quota(module)
        assert module.fail_json.call_args[1]["msg"] == _not_a_size(quota)

    @pytest.mark.parametrize(
        "name,account", [("new", "bar"), ("tenant1::new", "tenant1::bar")]
    )
    @pytest.mark.parametrize("quota,limit", SIZES)
    def test_size_is_sent_as_its_number_of_bytes(self, quota, limit, name, account):
        array = _twins()
        module = _module(name=name, account=account, quota=quota)
        _run(module, array)
        assert _changed(module) is True
        assert array.sent("POST")[0]["quota_limit"] == str(limit)
        assert array.bucket(name).quota_limit == limit
        # the same text on the bucket that now exists changes nothing
        again = _module(name=name, account=account, quota=quota)
        _run(again, array)
        assert _changed(again) is False
        # and replaces another limit with the same number of bytes
        array.bucket(name).quota_limit = 5
        update = _module(name=name, account=account, quota=quota)
        _run(update, array)
        assert _changed(update) is True
        assert array.sent("PATCH")[-1]["quota_limit"] == str(limit)

    @pytest.mark.parametrize("quota", [None, ""])
    def test_no_quota_asks_for_nothing(self, quota):
        array = _twins()
        module = _module(quota=quota)
        _run(module, array)
        assert _changed(module) is False
        assert array.bucket("foo").quota_limit == 2 * GIB


def _no_account(account, name):
    return (
        "The array reports that Object Store Account {0} does not exist, so "
        "bucket {1} is taken as absent.".format(account, name)
    )


class TestAbsentWithoutAccount:
    """state absent is not a failure when the account does not exist"""

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("eradicate", [False, True])
    @pytest.mark.parametrize(
        "name,account",
        [
            ("new", "nope"),
            ("tenant1::new", "tenant1::nope"),
            # a realm that does not exist is answered like a missing account
            ("tenant2::new", "tenant2::bar"),
            (" new ", " nope "),
        ],
    )
    def test_missing_account_and_bucket_is_unchanged_with_a_message(
        self, name, account, eradicate, check_mode
    ):
        array = _twins()
        module = _module(
            check_mode=check_mode,
            name=name,
            account=account,
            state="absent",
            eradicate=eradicate,
        )
        _run(module, array)
        assert _changed(module) is False
        assert module.exit_json.call_args[1]["msg"] == _no_account(account, name)
        assert array.writes == []
        assert array.client.get_object_store_accounts.call_count == 1
        assert array.client.get_buckets.call_count == 1

    @pytest.mark.parametrize(
        "name,account", [("foo", "bar"), ("tenant1::foo", "tenant1::bar")]
    )
    def test_second_run_after_the_account_was_removed(self, name, account):
        array = _twins()
        params = dict(name=name, account=account, state="absent", eradicate=True)
        module = _module(**params)
        _run(module, array)
        assert _changed(module) is True
        assert name not in array.buckets
        del array.accounts[account]
        again = _module(**params)
        _run(again, array)
        assert _changed(again) is False
        assert again.exit_json.call_args[1]["msg"] == _no_account(account, name)
        assert [write[0] for write in array.writes] == ["PATCH", "DELETE"]

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("eradicate", [False, True])
    @pytest.mark.parametrize("destroyed", [False, True])
    @pytest.mark.parametrize(
        "name,account,owner",
        [("foo", "nope", "bar"), ("tenant1::foo", "tenant1::nope", "tenant1::bar")],
    )
    def test_bucket_of_another_account_is_not_removed(
        self, name, account, owner, destroyed, eradicate, check_mode
    ):
        array = _twins()
        array.bucket(name).destroyed = destroyed
        module = _module(
            check_mode=check_mode,
            name=name,
            account=account,
            state="absent",
            eradicate=eradicate,
        )
        _run(module, array)
        assert _refusal(module, "absent") == (
            "Bucket {0} belongs to Object Store Account {1}, not {2}.".format(
                name, owner, account
            )
        )
        assert array.writes == []
        assert array.bucket(name).destroyed is destroyed

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("eradicate", [False, True])
    @pytest.mark.parametrize("destroyed", [False, True])
    @pytest.mark.parametrize("reference", ["name", "id", "none"])
    def test_bucket_the_array_returns_for_a_missing_account_is_left_alone(
        self, reference, destroyed, eradicate, check_mode
    ):
        # the array says that the account does not exist and still returns a
        # bucket that names it, or that names no account at all
        bucket = _bucket("foo", _account("bar"), destroyed=destroyed)
        if reference == "id":
            bucket.account.name = None
        elif reference == "none":
            bucket.account = None
        array = _Array(buckets=[bucket])
        module = _module(check_mode=check_mode, state="absent", eradicate=eradicate)
        _run(module, array)
        assert _failure(module) == (
            "Bucket foo exists, but the array reports that Object Store Account "
            "bar does not exist."
        )
        assert array.writes == []
        assert array.bucket("foo").destroyed is destroyed

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_refused_account_read_is_not_a_missing_account(self, check_mode):
        array = _twins()
        array.refuse["get_object_store_accounts"] = NOT_PERMITTED
        module = _module(check_mode=check_mode, state="absent")
        _run(module, array)
        assert _failure(module) == (
            "Failed to get Object Store Account bar. Error: Operation not permitted."
        )
        assert array.writes == []
        assert array.bucket("foo").destroyed is False

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_refused_bucket_read_is_not_a_missing_bucket(self, check_mode):
        array = _twins()
        array.refuse["get_buckets"] = NOT_PERMITTED
        module = _module(check_mode=check_mode, account="nope", state="absent")
        _run(module, array)
        assert _failure(module) == (
            "Failed to get Object Store Bucket foo. Error: Operation not permitted."
        )
        assert array.writes == []

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_missing_bucket_of_an_existing_account_has_no_message(self, check_mode):
        array = _twins()
        module = _module(check_mode=check_mode, name="new", state="absent")
        _run(module, array)
        assert _changed(module) is False
        assert "msg" not in module.exit_json.call_args[1]
        assert array.writes == []


def _not_shown(name, realm):
    return (
        "Bucket {0} cannot be looked up: realm {1} is not shown to the identity "
        "of this task.".format(name, realm)
    )


def _tenants(scope=None, fleet=None):
    """The same pair at array level, in tenant1 and in tenant2; tenant3 is empty."""
    accounts = [_account("bar"), _account("tenant1::bar"), _account("tenant2::bar")]
    return _Array(
        accounts=accounts,
        buckets=[
            _bucket("foo", accounts[0]),
            _bucket("tenant1::foo", accounts[1]),
            _bucket("tenant2::foo", accounts[2]),
        ],
        realms=["tenant3"],
        scope=scope,
        fleet=fleet,
    )


class TestAbsentRealmNotShown:
    """state absent tells a realm that is not shown from one that does not exist"""

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("eradicate", [False, True])
    @pytest.mark.parametrize(
        "name,account,realm",
        [
            # the account is missing in a realm that exists
            ("tenant1::new", "tenant1::nope", "tenant1"),
            ("TENANT1::new", "Tenant1::nope", "Tenant1"),
            # a realm without any account
            ("tenant3::new", "tenant3::bar", "tenant3"),
            # a name that is no realm
            ("tenant9::foo", "tenant9::bar", "tenant9"),
        ],
    )
    def test_realm_of_a_missing_account_is_read(
        self, name, account, realm, eradicate, check_mode
    ):
        array = _tenants()
        module = _module(
            check_mode=check_mode,
            name=name,
            account=account,
            state="absent",
            eradicate=eradicate,
        )
        _run(module, array)
        assert _changed(module) is False
        assert module.exit_json.call_args[1]["msg"] == _no_account(account, name)
        assert array.client.get_realms.call_args_list == [call(names=[realm])]
        assert array.writes == []

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("eradicate", [False, True])
    @pytest.mark.parametrize(
        "name,account,realm",
        [
            # the bucket and its account exist in the realm that is not shown
            ("tenant2::foo", "tenant2::bar", "tenant2"),
            ("TENANT2::foo", "Tenant2::bar", "Tenant2"),
            # they do not, which the identity of the task cannot know
            ("tenant2::new", "tenant2::nope", "tenant2"),
            ("tenant3::new", "tenant3::bar", "tenant3"),
        ],
    )
    def test_realm_that_is_not_shown_fails(
        self, name, account, realm, eradicate, check_mode
    ):
        array = _tenants(scope="tenant1")
        module = _module(
            check_mode=check_mode,
            name=name,
            account=account,
            state="absent",
            eradicate=eradicate,
        )
        _run(module, array)
        assert _failure(module) == _not_shown(name, realm)
        assert array.writes == []
        assert array.bucket("tenant2::foo").destroyed is False

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "name,account,realm",
        [
            ("tenant1::new", "tenant1::nope", "tenant1"),
            ("tenant9::new", "tenant9::bar", "tenant9"),
        ],
    )
    def test_realm_administrator_gets_no_change_in_its_realm_and_in_no_realm(
        self, name, account, realm, check_mode
    ):
        array = _tenants(scope="tenant1")
        module = _module(
            check_mode=check_mode, name=name, account=account, state="absent"
        )
        _run(module, array)
        assert _changed(module) is False
        assert module.exit_json.call_args[1]["msg"] == _no_account(account, name)
        assert array.client.get_realms.call_args_list == [call(names=[realm])]
        assert array.writes == []

    def test_realm_administrator_removes_the_bucket_of_its_realm(self):
        array = _tenants(scope="tenant1")
        module = _module(name="tenant1::foo", account="tenant1::bar", state="absent")
        _run(module, array)
        assert _changed(module) is True
        assert array.bucket("tenant1::foo").destroyed is True
        assert array.client.get_realms.call_count == 0

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("eradicate", [False, True])
    def test_array_level_pair_that_is_not_shown_is_taken_as_absent(
        self, eradicate, check_mode
    ):
        # no realm can be read for a name outside of any realm, so the answer
        # of the array is all the module has: the message passes it on
        array = _tenants(scope="tenant1")
        module = _module(check_mode=check_mode, state="absent", eradicate=eradicate)
        _run(module, array)
        assert _changed(module) is False
        assert module.exit_json.call_args[1]["msg"] == _no_account("bar", "foo")
        assert array.client.get_realms.call_count == 0
        assert array.writes == []
        assert array.bucket("foo").destroyed is False

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_array_level_name_reads_no_realm(self, check_mode):
        array = _tenants()
        module = _module(
            check_mode=check_mode, name="new", account="nope", state="absent"
        )
        _run(module, array)
        assert _changed(module) is False
        assert module.exit_json.call_args[1]["msg"] == _no_account("nope", "new")
        assert array.client.get_realms.call_count == 0

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("scope", [None, "tenant1"])
    @pytest.mark.parametrize("state,eradicate,destroyed", ADDRESSED)
    @pytest.mark.parametrize("name", ["tenant1::foo", "tenant1::new"])
    def test_no_realm_is_read_when_the_account_is_found(
        self, name, state, eradicate, destroyed, scope, check_mode
    ):
        # the realm is read only to judge an account the array reports as
        # missing: a task whose account is found costs no request more
        array = _tenants(scope=scope)
        array.bucket("tenant1::foo").destroyed = destroyed
        module = _module(
            check_mode=check_mode,
            name=name,
            account="tenant1::bar",
            state=state,
            eradicate=eradicate,
        )
        _run(module, array)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once()
        assert array.client.get_realms.call_count == 0

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("eradicate", [False, True])
    @pytest.mark.parametrize("scope", [None, "tenant1"])
    def test_destroyed_realm(self, scope, eradicate, check_mode):
        # the array administrator is shown a destroyed realm, which holds
        # nothing; a realm-scoped administrator is not shown it
        array = _tenants(scope=scope)
        array.destroyed_realms.add("tenant3")
        module = _module(
            check_mode=check_mode,
            name="tenant3::new",
            account="tenant3::bar",
            state="absent",
            eradicate=eradicate,
        )
        _run(module, array)
        if scope:
            assert _failure(module) == _not_shown("tenant3::new", "tenant3")
        else:
            assert _changed(module) is False
            assert module.exit_json.call_args[1]["msg"] == _no_account(
                "tenant3::bar", "tenant3::new"
            )
        assert array.client.get_realms.call_args_list == [call(names=["tenant3"])]
        assert array.writes == []

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_refused_realm_read_fails_with_the_array_message(self, check_mode):
        array = _tenants()
        array.refuse["get_realms"] = NOT_PERMITTED
        module = _module(
            check_mode=check_mode,
            name="tenant1::new",
            account="tenant1::nope",
            state="absent",
        )
        _run(module, array)
        assert _failure(module) == (
            "Failed to get realm tenant1. Error: Operation not permitted."
        )
        assert array.writes == []

    @pytest.mark.parametrize("scope", [None, "tenant1"])
    def test_no_realm_is_read_below_the_rest_version_of_realms(self, scope):
        array = _tenants(scope=scope)
        module = _module(name="tenant2::new", account="tenant2::nope", state="absent")
        _run(module, array, api_version="2.18")
        assert _changed(module) is False
        assert module.exit_json.call_args[1]["msg"] == _no_account(
            "tenant2::nope", "tenant2::new"
        )
        assert array.client.get_realms.call_count == 0

    def test_fleet_context_is_sent_with_the_realm_read(self):
        array = _tenants(scope="tenant1", fleet="array1")
        module = _module(name="tenant2::foo", account="tenant2::bar", state="absent")
        _run(module, array, api_version="2.24")
        assert _failure(module) == _not_shown("tenant2::foo", "tenant2")
        assert array.client.get_realms.call_args_list == [
            call(names=["tenant2"], context_names=["array1"])
        ]

    def test_no_realm_is_read_where_the_read_takes_no_fleet_context(self):
        array = _tenants(scope="tenant1", fleet="array1")
        module = _module(name="tenant2::new", account="tenant2::nope", state="absent")
        _run(module, array, api_version="2.23")
        assert _changed(module) is False
        assert array.client.get_realms.call_count == 0

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("scope", [None, "tenant1"])
    def test_state_present_fails_without_reading_the_realm(self, scope, check_mode):
        array = _tenants(scope=scope)
        module = _module(
            check_mode=check_mode, name="tenant2::new", account="tenant2::nope"
        )
        _run(module, array)
        assert _failure(module) == (
            "Object Store Account tenant2::nope does not exist."
        )
        assert array.client.get_realms.call_count == 0
        assert array.writes == []

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_bucket_of_another_account_in_a_shown_realm_is_not_removed(
        self, check_mode
    ):
        array = _tenants(scope="tenant1")
        module = _module(
            check_mode=check_mode,
            name="tenant1::foo",
            account="tenant1::nope",
            state="absent",
        )
        _run(module, array)
        assert _refusal(module, "absent") == (
            "Bucket tenant1::foo belongs to Object Store Account tenant1::bar, "
            "not tenant1::nope."
        )
        assert array.bucket("tenant1::foo").destroyed is False


def _blocked(name, account):
    return (
        "Bucket {0} is asked for as a public bucket, with "
        "block_new_public_policies and block_public_access both false, but "
        "Object Store Account {1} has block_new_public_policies set to true, "
        "so the array refuses the bucket access policy rule that makes the "
        "bucket public. Set block_new_public_policies to false on the account "
        "first. Nothing was created.".format(name, account)
    )


PUBLIC = dict(block_new_public_policies=False, block_public_access=False)

PAIRS = pytest.mark.parametrize(
    "name,account", [("foo", "bar"), ("tenant1::foo", "tenant1::bar")]
)


class TestPublicBucket:
    """A new bucket is made public only where its account allows the rule"""

    @PAIRS
    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("block_access", [False, True])
    def test_account_that_blocks_public_policies_refuses_before_the_create(
        self, block_access, check_mode, name, account
    ):
        array = _Array(
            accounts=[_account(account, block_policies=True, block_access=block_access)]
        )
        module = _module(check_mode=check_mode, name=name, account=account, **PUBLIC)
        _run(module, array)
        assert _failure(module) == _blocked(name, account)
        assert array.writes == []
        assert array.buckets == {}

    @PAIRS
    def test_rerun_after_the_account_was_opened_makes_the_public_bucket(
        self, name, account
    ):
        array = _Array(
            accounts=[_account(account, block_policies=True, block_access=True)]
        )
        params = dict(name=name, account=account, **PUBLIC)
        refused = _module(**params)
        _run(refused, array)
        assert _failure(refused) == _blocked(name, account)
        assert array.buckets == {}
        config = array.accounts[account].public_access_config
        config.block_new_public_policies = False
        config.block_public_access = False
        check = _module(check_mode=True, **params)
        _run(check, array)
        assert _changed(check) is True
        assert array.writes == []
        run = _module(**params)
        _run(run, array)
        assert _changed(run) is True
        bucket = array.bucket(name)
        assert bucket.public_access_config.block_new_public_policies is False
        assert bucket.public_access_config.block_public_access is False
        assert [
            (rule["actions"], rule["effect"], rule["principals"])
            for rule in array.rules[name]
        ] == [(["s3:GetObject"], "allow", {"all": True})]
        writes = len(array.writes)
        assert "msg" not in run.exit_json.call_args[1]
        for check_mode in (True, False):
            again = _module(check_mode=check_mode, **params)
            _run(again, array)
            assert _changed(again) is False
            # the bucket is public, so there is nothing to say about it
            assert "msg" not in again.exit_json.call_args[1]
        assert len(array.writes) == writes

    @PAIRS
    def test_account_that_blocks_only_public_access_takes_the_rule(self, name, account):
        array = _Array(accounts=[_account(account, block_access=True)])
        module = _module(name=name, account=account, **PUBLIC)
        _run(module, array)
        assert _changed(module) is True
        assert len(array.rules[name]) == 1

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "block_policies,block_access",
        [(None, None), (False, None), (None, False), (False, True), (True, False)],
    )
    def test_bucket_that_is_not_asked_for_as_public_is_created(
        self, block_policies, block_access, check_mode
    ):
        array = _Array(
            accounts=[_account("bar", block_policies=True, block_access=True)]
        )
        module = _module(
            check_mode=check_mode,
            block_new_public_policies=block_policies,
            block_public_access=block_access,
        )
        _run(module, array)
        assert _changed(module) is True
        assert ("foo" in array.buckets) is not check_mode
        assert array.sent("POST policy") == []
        assert array.sent("POST rule") == []

    @PAIRS
    def test_existing_bucket_in_a_blocking_account_is_not_refused(self, name, account):
        owner = _account(account, block_policies=True, block_access=True)
        array = _Array(accounts=[owner], buckets=[_bucket(name, owner)])
        params = dict(name=name, account=account, **PUBLIC)
        check = _module(check_mode=True, **params)
        _run(check, array)
        assert _changed(check) is True
        assert array.writes == []
        run = _module(**params)
        _run(run, array)
        assert _changed(run) is True
        assert array.bucket(name).public_access_config.block_public_access is False
        again = _module(**params)
        _run(again, array)
        assert _changed(again) is False
        # an existing bucket is given no rule: only its own settings are set
        assert [write[0] for write in array.writes] == ["PATCH"]
        # and every result says that the bucket is not public
        for module in (check, run, again):
            assert module.exit_json.call_args[1]["msg"] == _not_public(name)

    @pytest.mark.parametrize("eradicate", [False, True])
    def test_state_absent_in_a_blocking_account(self, eradicate):
        owner = _account("bar", block_policies=True, block_access=True)
        array = _Array(accounts=[owner], buckets=[_bucket("foo", owner)])
        module = _module(state="absent", eradicate=eradicate, **PUBLIC)
        _run(module, array)
        assert _changed(module) is True
        assert ("foo" in array.buckets) is not eradicate

    @pytest.mark.parametrize("config", ["missing", "empty"])
    def test_account_without_public_access_settings_is_not_judged(self, config):
        owner = _account("bar")
        if config == "missing":
            del owner.public_access_config
        else:
            owner.public_access_config = None
        array = _Array(accounts=[owner])
        module = _module(**PUBLIC)
        _run(module, array)
        assert _changed(module) is True
        assert len(array.rules["foo"]) == 1

    def test_blocking_account_is_not_judged_below_the_rest_version_of_the_blocks(
        self,
    ):
        array = _Array(accounts=[_account("bar", block_policies=True)])
        module = _module(**PUBLIC)
        _run(module, array, api_version="2.11")
        assert _changed(module) is True
        assert "foo" in array.buckets
        assert array.sent("POST policy") == []

    @pytest.mark.parametrize(
        "method,what",
        [
            ("post_buckets_bucket_access_policies", "bucket access policy"),
            ("post_buckets_bucket_access_policies_rules", "bucket access policy rule"),
        ],
    )
    def test_refusal_of_the_array_removes_the_new_bucket(self, method, what):
        # a refusal the account read does not foretell is answered after the
        # bucket has been created: the failure passes on the message of the
        # array, and the bucket the task created is removed again
        array = _Array(accounts=[_account("bar")])
        array.refuse[method] = NO_PUBLIC_RULE
        module = _module(**PUBLIC)
        _run(module, array)
        assert _failure(module) == (
            "Failed to set {0} for bucket foo. Error: {1}{2}".format(
                what, NO_PUBLIC_RULE, NEW_REMOVED
            )
        )
        assert "changed" not in module.fail_json.call_args[1]
        assert array.writes[-2:] == [
            ("PATCH", "foo", {"destroyed": True}),
            ("DELETE", "foo", None),
        ]
        assert "foo" not in array.buckets
        # the next run finds no bucket and is refused the same way
        again = _module(**PUBLIC)
        _run(again, array)
        assert _failure(again) == _failure(module)
        assert "foo" not in array.buckets


def _not_public(name):
    return (
        "Bucket {0} is not public: the array reports its public_status as "
        "bucket-and-objects-not-public. The bucket access policy rule that "
        "makes a bucket public is added only when the bucket is created. Add "
        "it with purefb_bucket_access.".format(name)
    )


def _public_rule(name):
    """The rule for all principals of a public bucket, as the module sends it"""
    return {
        "actions": ["s3:GetObject"],
        "effect": "allow",
        "principals": {"all": True},
        "resources": [name + "/*"],
    }


def _left_behind(name, account, block_policies=True, block_access=True):
    """A bucket whose public rule was refused after it had been created.

    Its own blocks are lifted and it has no rule; the account still has the
    blocks it is given.
    """
    owner = _account(account, block_policies=block_policies, block_access=block_access)
    bucket = _bucket(name, owner)
    bucket.public_access_config.block_new_public_policies = False
    bucket.public_access_config.block_public_access = False
    return _Array(accounts=[owner], buckets=[bucket])


class TestBucketThatIsNotPublic:
    """An existing bucket is given no rule, and the result says what it is"""

    @PAIRS
    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("blocked", [True, False])
    def test_bucket_left_without_its_rule_is_reported_as_not_public(
        self, blocked, check_mode, name, account
    ):
        # blocked or opened since, the account makes no difference
        array = _left_behind(name, account, blocked, blocked)
        module = _module(check_mode=check_mode, name=name, account=account, **PUBLIC)
        _run(module, array)
        assert _changed(module) is False
        assert module.exit_json.call_args[1]["msg"] == _not_public(name)
        assert array.writes == []
        assert name not in array.rules

    @PAIRS
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_other_change_of_such_a_bucket_is_made_and_the_result_says_the_same(
        self, check_mode, name, account
    ):
        array = _left_behind(name, account)
        module = _module(
            check_mode=check_mode,
            name=name,
            account=account,
            versioning="enabled",
            **PUBLIC
        )
        _run(module, array)
        assert _changed(module) is True
        assert module.exit_json.call_args[1]["msg"] == _not_public(name)
        assert (array.bucket(name).versioning == "enabled") is not check_mode
        assert array.sent("POST policy") == []
        assert array.sent("POST rule") == []

    @PAIRS
    @pytest.mark.parametrize(
        "bucket_blocks,account_blocks",
        [
            # the bucket is public
            (False, False),
            # it has the rule and blocks public access itself: the task
            # lifts that block
            (True, False),
            # it has the rule and its account blocks public access
            (False, True),
        ],
    )
    def test_bucket_with_the_public_rule_is_not_reported(
        self, bucket_blocks, account_blocks, name, account
    ):
        owner = _account(account, block_access=account_blocks)
        bucket = _bucket(name, owner)
        bucket.public_access_config.block_new_public_policies = False
        bucket.public_access_config.block_public_access = bucket_blocks
        array = _Array(accounts=[owner], buckets=[bucket])
        array.rules[name] = [_public_rule(name)]
        for check_mode in (True, False, False):
            module = _module(
                check_mode=check_mode, name=name, account=account, **PUBLIC
            )
            _run(module, array)
            module.fail_json.assert_not_called()
            assert "msg" not in module.exit_json.call_args[1]
        assert array.bucket(name).public_access_config.block_public_access is False
        assert array.sent("POST rule") == []

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "block_policies,block_access",
        [
            (None, None),
            (False, None),
            (None, False),
            (False, True),
            (True, False),
            (True, True),
        ],
    )
    def test_task_that_does_not_ask_for_a_public_bucket_says_nothing(
        self, block_policies, block_access, check_mode
    ):
        array = _left_behind("foo", "bar")
        module = _module(
            check_mode=check_mode,
            block_new_public_policies=block_policies,
            block_public_access=block_access,
        )
        _run(module, array)
        module.fail_json.assert_not_called()
        assert "msg" not in module.exit_json.call_args[1]

    def test_nothing_is_said_below_the_rest_version_of_the_blocks(self):
        array = _left_behind("foo", "bar")
        module = _module(**PUBLIC)
        _run(module, array, api_version="2.11")
        assert _changed(module) is False
        assert "msg" not in module.exit_json.call_args[1]

    def test_bucket_without_a_public_status_is_not_judged(self):
        array = _left_behind("foo", "bar")
        array.status = False
        module = _module(**PUBLIC)
        _run(module, array)
        assert _changed(module) is False
        assert "msg" not in module.exit_json.call_args[1]

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_recovered_bucket_is_reported_by_the_next_run(self, check_mode):
        array = _left_behind("foo", "bar")
        array.bucket("foo").destroyed = True
        recover = _module(check_mode=check_mode, **PUBLIC)
        _run(recover, array)
        assert _changed(recover) is True
        assert array.sent("POST rule") == []
        array.bucket("foo").destroyed = False
        again = _module(check_mode=check_mode, **PUBLIC)
        _run(again, array)
        assert _changed(again) is False
        assert again.exit_json.call_args[1]["msg"] == _not_public("foo")


class TestContextOnEveryRequest:
    """With a context every request of a task carries it, a read as a write.

    A request without it goes to the array that receives the request, so a
    bucket read on the fleet member the task names is changed or removed
    there and nowhere else. Without a context no request carries one.
    """

    # (the task, whether the bucket is destroyed before it, the requests it sends)
    TASKS = [
        (
            dict(
                name="new",
                quota="1G",
                versioning="enabled",
                block_new_public_policies=False,
                block_public_access=False,
                eradication_mode="retention-based",
            ),
            False,
            ["POST", "PATCH", "PATCH", "POST policy", "POST rule", "PATCH"],
        ),
        (
            dict(
                quota="3G",
                hard_limit=True,
                versioning="enabled",
                block_public_access=False,
                eradication_mode="retention-based",
                retention_lock="ratcheted",
                object_lock_enabled=True,
            ),
            False,
            ["PATCH"] * 6,
        ),
        (dict(state="absent"), False, ["PATCH"]),
        (dict(state="absent", eradicate=True), False, ["PATCH", "DELETE"]),
        (dict(state="absent", eradicate=True), True, ["DELETE"]),
        (dict(), True, ["PATCH"]),
        (dict(name="tenant2::new", account="tenant2::nope", state="absent"), False, []),
    ]

    @staticmethod
    def _run(task, destroyed, context, fleet=None):
        array = _twins()
        array.fleet = fleet
        array.realms.add("tenant2")
        array.bucket("foo").destroyed = destroyed
        module = _module(context=context, **task)
        _run(module, array)
        module.fail_json.assert_not_called()
        return array

    @pytest.mark.parametrize("task,destroyed,writes", TASKS)
    def test_every_request_carries_the_context_of_the_task(
        self, task, destroyed, writes
    ):
        array = self._run(task, destroyed, "array2")
        assert [kind for kind, name, body in array.writes] == writes
        # the reads of the account and the bucket, or of the realm, and the writes
        assert len(array.contexts) >= len(writes) + 2
        assert array.contexts == [["array2"]] * len(array.contexts)

    @pytest.mark.parametrize("task,destroyed,writes", TASKS)
    def test_fleet_member_sends_its_own_name_with_every_request(
        self, task, destroyed, writes
    ):
        array = self._run(task, destroyed, "", fleet="array1")
        assert [kind for kind, name, body in array.writes] == writes
        assert array.contexts == [["array1"]] * len(array.contexts)

    @pytest.mark.parametrize("task,destroyed,writes", TASKS)
    def test_no_request_carries_a_context_without_one(self, task, destroyed, writes):
        array = self._run(task, destroyed, "")
        assert [kind for kind, name, body in array.writes] == writes
        assert len(array.contexts) >= len(writes) + 2
        assert array.contexts == [None] * len(array.contexts)


class TestContextOnAnArrayWithoutFleets:
    """Below REST 2.17 an array has no fleets and no request carries a context.

    Every request of the task is carried out on the array that receives it.
    A context that names that array asks for just that. A context that names
    another array fails the task, whatever its state and in check mode,
    before the account or the bucket is read and before anything is written.
    """

    TASKS = TestContextOnEveryRequest.TASKS
    NO_FLEET = (
        "Array {0} named in context is not in the fleet. Error: Purity//FB on "
        "array array1 (REST API version {1}) has no fleets, which start with "
        "REST API version 2.17."
    )

    @staticmethod
    def _run(task, destroyed, context, api_version="2.16", check_mode=False):
        array = _twins()
        array.realms.add("tenant2")
        array.bucket("foo").destroyed = destroyed
        module = _module(check_mode=check_mode, context=context, **task)
        _run(module, array, api_version=api_version)
        return module, array

    def test_module_runs_with_the_check_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        assert (
            sys.modules[MOD].fail_if_context_without_fleet
            is real_common.fail_if_context_without_fleet
        )

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("api_version", ["2.15", "2.16"])
    @pytest.mark.parametrize("context", ["array2", "array1,array2", "fleet1"])
    @pytest.mark.parametrize("task,destroyed,writes", TASKS)
    def test_context_that_names_another_array_fails_before_any_request(
        self, task, destroyed, writes, context, api_version, check_mode
    ):
        module, array = self._run(task, destroyed, context, api_version, check_mode)
        assert _failure(module) == self.NO_FLEET.format(context, api_version)
        assert array.writes == []
        # neither the account nor the bucket was read: only the name of the array
        assert array.contexts == []
        assert array.client.mock_calls == [call.get_arrays()]

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("context", ["array1", "ARRAY1", " array1 "])
    @pytest.mark.parametrize("task,destroyed,writes", TASKS)
    def test_context_that_names_the_array_itself_is_carried_out_on_it(
        self, task, destroyed, writes, context, check_mode
    ):
        """What the same task sends without a context, after one read of
        the name of the array."""
        module, array = self._run(task, destroyed, context, check_mode=check_mode)
        plain, twin = self._run(task, destroyed, "", check_mode=check_mode)
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args == plain.exit_json.call_args
        assert array.writes == twin.writes
        assert [kind for kind, name, body in array.writes] == (
            [] if check_mode else writes
        )
        assert array.contexts == twin.contexts
        assert set(array.contexts) == {None}
        assert array.client.mock_calls == [call.get_arrays()] + twin.client.mock_calls
        assert twin.client.get_arrays.call_count == 0

    @pytest.mark.parametrize("api_version", ["2.15", "2.16", "2.17", "2.30"])
    @pytest.mark.parametrize("task,destroyed,writes", TASKS)
    def test_task_without_a_context_does_not_read_the_name_of_the_array(
        self, task, destroyed, writes, api_version
    ):
        module, array = self._run(task, destroyed, "", api_version)
        module.fail_json.assert_not_called()
        assert array.client.get_arrays.call_count == 0
        assert set(array.contexts) == {None}

    @pytest.mark.parametrize("api_version", ["2.17", "2.24", "2.30"])
    @pytest.mark.parametrize("task,destroyed,writes", TASKS)
    def test_array_with_fleets_is_left_to_answer_for_the_context(
        self, task, destroyed, writes, api_version
    ):
        """Unchanged: from REST 2.17 every request carries the context and
        the name of the array is not read for it."""
        module, array = self._run(task, destroyed, "array2", api_version)
        module.fail_json.assert_not_called()
        assert array.client.get_arrays.call_count == 0
        assert array.contexts == [["array2"]] * len(array.contexts)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("state", ["present", "absent"])
    def test_name_of_the_array_that_cannot_be_read_fails_the_task(
        self, state, check_mode
    ):
        array = _twins()
        array.refuse["get_arrays"] = NOT_PERMITTED
        module = _module(check_mode=check_mode, state=state, context="array2")
        _run(module, array, api_version="2.16")
        assert _failure(module) == (
            "Failed to read the name of the array, which context array2 is "
            "compared with. Error: " + NOT_PERMITTED
        )
        assert array.writes == []
        assert array.contexts == []

    @pytest.mark.parametrize("state", ["present", "absent"])
    def test_name_that_is_no_bucket_is_settled_before_the_context(self, state):
        """Unchanged: what the names of the task alone decide comes before
        the array is contacted."""
        array = _twins()
        module = _module(state=state, name="foo*", context="array2")
        _run(module, array, api_version="2.16")
        array.login.assert_not_called()


class TestDefaultRetentionOfANewBucket:
    """default_retention of a new bucket is read before the bucket is created.

    A real run refuses a value that is no number of days before it asks the
    array to create anything. Check mode refuses it as well, with the same
    message, and does not report a bucket that a real run would not create.
    """

    NOT_DAYS = (
        'default_retention must be a number of days (1-365000) or "" to clear, '
        "got {0}"
    )
    OUT_OF_RANGE = "default_retention must be between 1 and 365000 days"
    REFUSED = [
        ("soon", NOT_DAYS),
        ("2w", NOT_DAYS),
        ("1.5", NOT_DAYS),
        ("0", OUT_OF_RANGE),
        ("365001d", OUT_OF_RANGE),
        ("-1", OUT_OF_RANGE),
    ]

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("value,message", REFUSED)
    def test_value_that_is_no_number_of_days_fails_before_the_create(
        self, value, message, check_mode
    ):
        array = _twins()
        module = _module(check_mode=check_mode, name="new", default_retention=value)
        _run(module, array)
        assert _failure(module) == message.format(value)
        assert array.writes == []
        assert "new" not in array.buckets

    @pytest.mark.parametrize("value,message", REFUSED)
    def test_check_mode_and_a_real_run_say_the_same(self, value, message):
        results = []
        for check_mode in (True, False):
            module = _module(check_mode=check_mode, name="new", default_retention=value)
            _run(module, _twins())
            results.append((module.fail_json.call_args, module.exit_json.call_args))
        assert results[0] == results[1]

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("value", [None, "", "7", "7d", " 30D "])
    def test_number_of_days_creates_the_bucket_as_before(self, value, check_mode):
        # a default retention period comes with a default retention mode
        array = _twins()
        module = _module(
            check_mode=check_mode,
            name="new",
            default_retention=value,
            retention_mode="governance" if value else None,
        )
        _run(module, array)
        assert _changed(module) is True
        assert [kind for kind, name, body in array.writes] == (
            [] if check_mode else ["POST", "PATCH"]
        )

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_existing_bucket_is_refused_in_both_modes_as_before(self, check_mode):
        array = _twins()
        module = _module(check_mode=check_mode, default_retention="soon")
        _run(module, array)
        assert _failure(module) == self.NOT_DAYS.format("soon")
        assert array.writes == []

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("name", ["new", "foo"])
    def test_removing_task_does_not_read_the_value(self, name, check_mode):
        array = _twins()
        module = _module(
            check_mode=check_mode, state="absent", name=name, default_retention="soon"
        )
        _run(module, array)
        assert _changed(module) is (name == "foo")


def _no_pair_for_a_new_bucket(name, given, missing):
    return (
        "Bucket {0} cannot be created with {1} and without {2}: the array takes "
        "a default retention period and a default retention mode only together. "
        "Set {2} as well. Nothing was created.".format(name, given, missing)
    )


def _no_pair_left(name, given, missing):
    return (
        "Bucket {0} would be left with {1} and without {2}: the array takes a "
        "default retention period and a default retention mode only together. "
        'Set both, or clear both with "". Nothing was changed.'.format(
            name, given, missing
        )
    )


# tasks that give a default retention period or a default retention mode, and
# not both, with the option that is given and the one that is missing
ONE_OF_THE_PAIR = [
    ({"default_retention": "7"}, "default_retention", "retention_mode"),
    (
        {"default_retention": "7d", "retention_mode": ""},
        "default_retention",
        "retention_mode",
    ),
    (
        {
            "default_retention": "7",
            "object_lock_enabled": True,
            "versioning": "enabled",
        },
        "default_retention",
        "retention_mode",
    ),
    ({"retention_mode": "governance"}, "retention_mode", "default_retention"),
    (
        {"retention_mode": "governance", "default_retention": ""},
        "retention_mode",
        "default_retention",
    ),
]

# tasks that give both or neither
WHOLE_PAIR = [
    {},
    {"retention_mode": "", "default_retention": ""},
    {"retention_mode": "governance", "default_retention": "7"},
    {"retention_mode": "governance", "default_retention": "7d", "quota": "1G"},
]


class TestRetentionPairOfANewBucket:
    """A new bucket is given a default retention period and a default
    retention mode, or neither.

    The array refuses the request that sets one of the two without the
    other, and that request follows the one that creates the bucket. Such a
    task is refused before the bucket is created. In check mode the bucket
    can be one that an earlier task of the play creates, so check mode
    reports the change with a warning.
    """

    @pytest.mark.parametrize("params,given,missing", ONE_OF_THE_PAIR)
    def test_one_of_the_two_fails_before_the_create(self, params, given, missing):
        array = _twins()
        module = _module(name="new", **params)
        _run(module, array)
        assert _failure(module) == _no_pair_for_a_new_bucket("new", given, missing)
        module.warn.assert_not_called()
        assert array.writes == []
        assert "new" not in array.buckets

    @pytest.mark.parametrize("params,given,missing", ONE_OF_THE_PAIR)
    def test_check_mode_warns_and_reports_the_change(self, params, given, missing):
        # the bucket may be created, with the other of the two, by an earlier
        # task of the play, which check mode did not create either
        array = _twins()
        module = _module(check_mode=True, name="new", **params)
        _run(module, array)
        assert _changed(module) is True
        module.warn.assert_called_once_with(
            "Bucket new cannot be created with {0} and without {1}: the array "
            "takes a default retention period and a default retention mode only "
            "together. A real run fails unless an earlier task has created the "
            "bucket with {1} set.".format(given, missing)
        )
        assert array.writes == []
        assert "new" not in array.buckets

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_task_that_follows_the_create_is_a_change_the_array_takes(self, check_mode):
        # what the warning of check mode speaks of: once the bucket has a
        # mode, the period alone is a change of that bucket
        array = _twins()
        array.strict = True
        create = _module(
            name="new",
            versioning="enabled",
            object_lock_enabled=True,
            retention_mode="governance",
            default_retention="7",
        )
        _run(create, array)
        assert _changed(create) is True
        module = _module(
            check_mode=check_mode,
            name="new",
            object_lock_enabled=True,
            default_retention="14",
        )
        _run(module, array)
        assert _changed(module) is True
        module.warn.assert_not_called()
        days = array.bucket("new").object_lock_config.default_retention // MS_PER_DAY
        assert days == (7 if check_mode else 14)

    def test_the_array_refuses_such_a_bucket_after_it_has_created_it(self):
        # what the refusal saves the task from: the request that follows the
        # create is answered with the rule of the array
        array = _twins()
        bucket = _bucket("new", array.accounts["bar"])
        array.buckets["new"] = bucket
        res = array.client.patch_buckets(
            names=["new"],
            bucket={
                "object_lock_config": {
                    "default_retention_mode": "",
                    "default_retention": str(7 * MS_PER_DAY),
                }
            },
        )
        assert _error_message(res) == ONE_OF_TWO
        assert bucket.object_lock_config.default_retention is None

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("params", WHOLE_PAIR)
    def test_both_or_neither_creates_the_bucket(self, params, check_mode):
        array = _twins()
        module = _module(check_mode=check_mode, name="new", **params)
        _run(module, array)
        assert _changed(module) is True
        assert [kind for kind, name, body in array.writes] == (
            [] if check_mode else ["POST", "PATCH"]
        )
        if not check_mode:
            days = (params.get("default_retention") or "").rstrip("d")
            assert array.sent("PATCH")[0]["object_lock_config"] == {
                "default_retention_mode": params.get("retention_mode") or "",
                "enabled": False,
                "freeze_locked_objects": False,
                "default_retention": str(int(days) * MS_PER_DAY) if days else "",
            }

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_value_that_is_no_number_of_days_is_said_first(self, check_mode):
        array = _twins()
        module = _module(check_mode=check_mode, name="new", default_retention="soon")
        _run(module, array)
        assert "must be a number of days" in _failure(module)

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_rest_version_without_object_lock_settings_is_not_judged(self, check_mode):
        # below the REST version of these settings neither option is sent
        array = _twins()
        module = _module(check_mode=check_mode, name="new", default_retention="7")
        _run(module, array, api_version="2.7")
        assert _changed(module) is True
        if not check_mode:
            assert array.sent("PATCH") == [
                {"retention_lock": "unlocked", "versioning": None}
            ]

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_destroyed_bucket_is_recovered_as_before(self, check_mode):
        # a bucket that is recovered is given none of the settings
        array = _twins()
        array.bucket("foo").destroyed = True
        module = _module(check_mode=check_mode, default_retention="7")
        _run(module, array)
        assert _changed(module) is True
        assert array.sent("PATCH") == ([] if check_mode else [{"destroyed": False}])

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_removing_task_is_not_judged(self, check_mode):
        array = _twins()
        module = _module(check_mode=check_mode, state="absent", default_retention="7")
        _run(module, array)
        assert _changed(module) is True


class TestRetentionPairOfAnExistingBucket:
    """A change never leaves a bucket with a default retention period or a
    default retention mode, and not both.

    The array refuses such a change. The task is refused before anything is
    changed, in check mode too, so that nothing else the task asks for is
    changed either.
    """

    @staticmethod
    def _array(mode=None, days=None, ratcheted=False):
        array = _twins()
        bucket = array.bucket("foo")
        bucket.versioning = "enabled"
        bucket.object_lock_config.enabled = True
        bucket.object_lock_config.default_retention_mode = mode
        bucket.object_lock_config.default_retention = (
            days * MS_PER_DAY if days else None
        )
        if ratcheted:
            bucket.retention_lock = "ratcheted"
        return array

    @staticmethod
    def _task(check_mode=False, **params):
        return _module(check_mode=check_mode, object_lock_enabled=True, **params)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("params,given,missing", ONE_OF_THE_PAIR)
    def test_one_of_the_two_on_a_bucket_without_them_changes_nothing(
        self, params, given, missing, check_mode
    ):
        array = self._array()
        params = dict(params, object_lock_enabled=True)
        module = _module(check_mode=check_mode, quota="3G", **params)
        _run(module, array)
        assert _failure(module) == _no_pair_left("foo", given, missing)
        assert array.writes == []
        assert array.bucket("foo").quota_limit == 2 * GIB

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_nothing_else_of_the_task_is_changed(self, check_mode):
        # versioning is changed before the object lock settings are
        array = self._array()
        array.bucket("foo").versioning = "suspended"
        module = self._task(
            check_mode=check_mode, versioning="enabled", default_retention="7"
        )
        _run(module, array)
        assert _failure(module) == _no_pair_left(
            "foo", "default_retention", "retention_mode"
        )
        assert array.writes == []
        assert array.bucket("foo").versioning == "suspended"

    @pytest.mark.parametrize(
        "params,given,missing",
        [
            ({"retention_mode": ""}, "default_retention", "retention_mode"),
            ({"default_retention": ""}, "retention_mode", "default_retention"),
        ],
    )
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_one_of_the_two_cleared_alone_changes_nothing(
        self, params, given, missing, check_mode
    ):
        array = self._array(mode="governance", days=7)
        module = self._task(check_mode=check_mode, **params)
        _run(module, array)
        assert _failure(module) == _no_pair_left("foo", given, missing)
        assert array.writes == []

    def test_both_cleared_together(self):
        array = self._array(mode="governance", days=7)
        module = self._task(retention_mode="", default_retention="")
        _run(module, array)
        assert _changed(module) is True
        assert array.sent("PATCH") == [
            {
                "object_lock_config": {
                    "default_retention_mode": "",
                    "default_retention": "",
                }
            }
        ]
        again = self._task(retention_mode="", default_retention="")
        _run(again, array)
        assert _changed(again) is False

    @pytest.mark.parametrize(
        "params,change",
        [
            ({"default_retention": "14"}, {"default_retention": str(14 * MS_PER_DAY)}),
            (
                {"retention_mode": "compliance"},
                {"default_retention_mode": "compliance"},
            ),
            (
                {"retention_mode": "compliance", "default_retention": "14"},
                {
                    "default_retention_mode": "compliance",
                    "default_retention": str(14 * MS_PER_DAY),
                },
            ),
        ],
    )
    def test_one_of_the_two_changed_on_a_bucket_that_has_both(self, params, change):
        array = self._array(mode="governance", days=7)
        module = self._task(**params)
        _run(module, array)
        assert _changed(module) is True
        assert array.sent("PATCH") == [{"object_lock_config": change}]
        again = self._task(**params)
        _run(again, array)
        assert _changed(again) is False

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_both_set_on_a_bucket_without_them(self, check_mode):
        array = self._array()
        module = self._task(
            check_mode=check_mode, retention_mode="governance", default_retention="7"
        )
        _run(module, array)
        assert _changed(module) is True
        assert array.sent("PATCH") == (
            []
            if check_mode
            else [
                {
                    "object_lock_config": {
                        "default_retention_mode": "governance",
                        "default_retention": str(7 * MS_PER_DAY),
                    }
                }
            ]
        )

    @pytest.mark.parametrize(
        "params", [{"default_retention": "7"}, {"retention_mode": "governance"}]
    )
    def test_values_the_bucket_has_change_nothing(self, params):
        array = self._array(mode="governance", days=7)
        module = self._task(**params)
        _run(module, array)
        assert _changed(module) is False
        assert array.writes == []

    @pytest.mark.parametrize(
        "mode,params,warning",
        [
            (
                "compliance",
                {"retention_mode": ""},
                "Changing retention_mode can only be performed by Pure Technical "
                "Support.",
            ),
            (
                "governance",
                {"default_retention": ""},
                "Default retention can only be reduced by Pure Technical Support.",
            ),
            (
                "governance",
                {"default_retention": "3"},
                "Default retention can only be reduced by Pure Technical Support.",
            ),
        ],
    )
    def test_change_a_ratcheted_bucket_does_not_take_is_not_judged(
        self, mode, params, warning
    ):
        # the bucket keeps both, and the warning is given once
        array = self._array(mode=mode, days=7, ratcheted=True)
        module = self._task(**params)
        _run(module, array)
        assert _changed(module) is False
        assert array.writes == []
        module.warn.assert_called_once_with(warning)

    def test_warning_of_the_object_lock_settings_is_given_once(self):
        array = self._array(mode="governance", days=7)
        module = _module(default_retention="14")
        _run(module, array)
        assert _changed(module) is True
        module.warn.assert_called_once_with("Object lock cannot be disabled.")

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_task_without_the_two_options_is_not_judged(self, check_mode):
        # whatever the bucket is read with, a task that gives neither
        # option changes neither
        array = self._array()
        array.bucket("foo").object_lock_config.default_retention_mode = "governance"
        module = self._task(check_mode=check_mode, quota="3G")
        _run(module, array)
        assert _changed(module) is True

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_rest_version_without_object_lock_settings_is_not_judged(self, check_mode):
        array = self._array()
        module = self._task(check_mode=check_mode, default_retention="7")
        _run(module, array, api_version="2.7")
        assert _changed(module) is False
        assert array.writes == []


def _other_changes(body):
    """Refuse every change of a bucket but the one that destroys it"""
    return None if body.get("destroyed") else NOT_PERMITTED


# settings of a new bucket the array refuses after it has created the bucket,
# with the start of the failure and the message of the array
UPDATE_FAILED = "Object Store Bucket foo creation update failed. Error: "
REFUSED_AFTER_THE_CREATE = [
    (
        {"retention_mode": "governance", "default_retention": "7"},
        UPDATE_FAILED,
        LOCK_IS_OFF,
    ),
    ({"object_lock_enabled": True}, UPDATE_FAILED, LOCK_NEEDS_VERSIONING),
    (
        {"object_lock_enabled": True, "versioning": "suspended"},
        UPDATE_FAILED,
        LOCK_AND_SUSPENDED,
    ),
    (
        {
            "object_lock_enabled": True,
            "versioning": "enabled",
            "retention_mode": "governance",
            "default_retention": "40000",
        },
        UPDATE_FAILED,
        RETENTION_RANGE.format(40000),
    ),
    (
        {"eradication_mode": "retention-based"},
        "Failed to set Bucket Eradication config for bucket foo. Error: ",
        MODE_NEEDS_LOCK,
    ),
]


class TestNewBucketIsRemoved:
    """A new bucket whose settings the array refuses is removed again.

    The settings follow the request that creates the bucket. When one of
    them is refused the task fails with the message of the array and
    destroys and eradicates the bucket it has just created, so that no
    bucket is left without the settings it was asked for.
    """

    @staticmethod
    def _array(**kwargs):
        array = _Array(accounts=[_account("bar")], **kwargs)
        array.strict = True
        return array

    @pytest.mark.parametrize("params,start,message", REFUSED_AFTER_THE_CREATE)
    def test_refused_setting_removes_the_new_bucket(self, params, start, message):
        array = self._array()
        module = _module(**params)
        _run(module, array)
        assert _failure(module) == start + message + NEW_REMOVED
        assert "changed" not in module.fail_json.call_args[1]
        assert array.writes[0][0] == "POST"
        assert array.writes[-2:] == [
            ("PATCH", "foo", {"destroyed": True}),
            ("DELETE", "foo", None),
        ]
        assert array.buckets == {}
        # the same task is refused the same way again
        again = _module(**params)
        _run(again, array)
        assert _failure(again) == start + message + NEW_REMOVED
        assert array.buckets == {}

    @pytest.mark.parametrize("params,start,message", REFUSED_AFTER_THE_CREATE)
    def test_check_mode_sends_nothing(self, params, start, message):
        array = self._array()
        module = _module(check_mode=True, **params)
        _run(module, array)
        assert _changed(module) is True
        assert array.writes == []

    @pytest.mark.parametrize(
        "option,params,start",
        [
            (
                "public_access_config",
                {"block_public_access": False},
                "Failed to set Public Access config for bucket foo. Error: ",
            ),
            (
                "eradication_config",
                {"eradication_mode": "permission-based"},
                "Failed to set Bucket Eradication config for bucket foo. Error: ",
            ),
            ("versioning", {"versioning": "enabled"}, UPDATE_FAILED),
        ],
    )
    def test_any_refused_change_removes_the_new_bucket(self, option, params, start):
        array = self._array()
        array.refuse_change = lambda body: NOT_PERMITTED if body.get(option) else None
        module = _module(**params)
        _run(module, array)
        assert _failure(module) == start + NOT_PERMITTED + NEW_REMOVED
        assert array.writes[-2:] == [
            ("PATCH", "foo", {"destroyed": True}),
            ("DELETE", "foo", None),
        ]
        assert array.buckets == {}

    def test_versioning_refused_on_an_old_rest_version(self):
        array = self._array()
        array.refuse_change = _other_changes
        module = _module(versioning="enabled")
        _run(module, array, api_version="2.4")
        assert _failure(module) == (
            "Object Store Bucket foo created but versioning state failed. Error: "
            + NOT_PERMITTED
            + NEW_REMOVED
        )
        assert array.buckets == {}

    @pytest.mark.parametrize("name", [" foo ", "FOO"])
    def test_bucket_is_removed_under_the_name_the_array_created_it_with(self, name):
        array = self._array()
        module = _module(name=name, eradication_mode="retention-based")
        _run(module, array)
        assert MODE_NEEDS_LOCK + NEW_REMOVED in _failure(module)
        assert array.writes[-2:] == [
            ("PATCH", name.strip(), {"destroyed": True}),
            ("DELETE", name.strip(), None),
        ]
        assert array.buckets == {}

    def test_answer_without_the_bucket_leaves_the_name_of_the_task(self):
        array = self._array()
        created = array.client.post_buckets.side_effect

        def post(**kwargs):
            res = created(**kwargs)
            return _ok() if res.status_code == 200 else res

        array.client.post_buckets.side_effect = post
        module = _module(eradication_mode="retention-based")
        _run(module, array)
        assert MODE_NEEDS_LOCK + NEW_REMOVED in _failure(module)
        assert array.writes[-2:] == [
            ("PATCH", "foo", {"destroyed": True}),
            ("DELETE", "foo", None),
        ]

    def test_removal_carries_the_context_of_the_task(self):
        array = self._array(fleet="array1")
        module = _module(eradication_mode="retention-based")
        _run(module, array)
        assert MODE_NEEDS_LOCK + NEW_REMOVED in _failure(module)
        assert array.buckets == {}
        assert array.contexts and set(map(tuple, array.contexts)) == {("array1",)}

    def test_refused_removal_says_that_the_bucket_is_left(self):
        array = self._array()
        array.refuse_change = lambda body: NOT_PERMITTED
        module = _module(versioning="enabled")
        _run(module, array)
        assert _failure(module) == (
            UPDATE_FAILED + NOT_PERMITTED + NEW_LEFT + NOT_PERMITTED
        )
        assert module.fail_json.call_args[1]["changed"] is True
        assert array.sent("DELETE") == []
        assert array.bucket("foo").destroyed is False

    def test_refused_eradication_recovers_the_bucket_and_says_that_it_is_left(self):
        # a bucket the array does not eradicate is not left destroyed, to be
        # eradicated later: it is recovered, as the create left it
        array = self._array()
        array.refuse["delete_buckets"] = NOT_PERMITTED
        module = _module(eradication_mode="retention-based")
        _run(module, array)
        assert _failure(module) == (
            "Failed to set Bucket Eradication config for bucket foo. Error: "
            + MODE_NEEDS_LOCK
            + NEW_NOT_ERADICATED
            + NOT_PERMITTED
        )
        assert module.fail_json.call_args[1]["changed"] is True
        assert array.writes[-3:] == [
            ("PATCH", "foo", {"destroyed": True}),
            ("DELETE", "foo", None),
            ("PATCH", "foo", {"destroyed": False}),
        ]
        assert array.bucket("foo").destroyed is False
        # the next run finds the bucket and is refused by the array, as a
        # change of a bucket that exists: nothing is removed
        again = _module(eradication_mode="retention-based")
        _run(again, array)
        assert _failure(again) == (
            "Failed to update Eradication config correctly for bucket foo. "
            "Error: " + MODE_NEEDS_LOCK
        )
        assert array.bucket("foo").destroyed is False

    def test_refused_eradication_and_recovery_says_that_the_bucket_is_destroyed(self):
        array = self._array()
        array.refuse["delete_buckets"] = NOT_PERMITTED
        array.refuse_change = lambda body: (
            NOT_RECOVERED if body.get("destroyed") is False else None
        )
        module = _module(eradication_mode="retention-based")
        _run(module, array)
        assert _failure(module) == (
            "Failed to set Bucket Eradication config for bucket foo. Error: "
            + MODE_NEEDS_LOCK
            + NEW_DESTROYED
            + NOT_PERMITTED
            + " It could not be recovered either. Error: "
            + NOT_RECOVERED
        )
        assert module.fail_json.call_args[1]["changed"] is True
        assert array.bucket("foo").destroyed is True

    @pytest.mark.parametrize("other", ["foo", "tenant1::foo"])
    def test_answer_that_names_another_bucket_never_removes_that_bucket(self, other):
        # the bucket is removed under the name the create was sent with,
        # whatever the answer to the create carries
        array = _twins()
        array.strict = True
        created = array.client.post_buckets.side_effect

        def post(**kwargs):
            res = created(**kwargs)
            return _ok([array.bucket(other)]) if res.status_code == 200 else res

        array.client.post_buckets.side_effect = post
        module = _module(name="new", eradication_mode="retention-based")
        _run(module, array)
        assert MODE_NEEDS_LOCK + NEW_REMOVED in _failure(module)
        assert array.writes[-2:] == [
            ("PATCH", "new", {"destroyed": True}),
            ("DELETE", "new", None),
        ]
        assert sorted(array.buckets) == ["foo", "tenant1::foo"]
        assert array.bucket(other).destroyed is False

    def test_answer_with_several_buckets_leaves_the_name_of_the_task(self):
        array = _twins()
        array.strict = True
        created = array.client.post_buckets.side_effect

        def post(**kwargs):
            res = created(**kwargs)
            if res.status_code != 200:
                return res
            return _ok([array.bucket("foo"), array.bucket("new")])

        array.client.post_buckets.side_effect = post
        module = _module(name="new", eradication_mode="retention-based")
        _run(module, array)
        assert MODE_NEEDS_LOCK + NEW_REMOVED in _failure(module)
        assert sorted(array.buckets) == ["foo", "tenant1::foo"]
        assert array.bucket("foo").destroyed is False

    @pytest.mark.parametrize("raises", [True, False])
    def test_create_that_is_not_accepted_removes_nothing(self, raises):
        # a create that raises, and one that is refused, have created nothing
        array = _twins()
        array.strict = True
        if raises:
            array.client.post_buckets.side_effect = RuntimeError("connection lost")
        else:
            array.refuse["post_buckets"] = OTHER_REALM
        module = _module(name="new", eradication_mode="retention-based")
        try:
            _run(module, array)
        except RuntimeError:
            assert raises
        assert [body for body in array.sent("PATCH") if "destroyed" in body] == []
        assert array.sent("DELETE") == []
        assert sorted(array.buckets) == ["foo", "tenant1::foo"]
        assert not [key for key in array.buckets if array.buckets[key].destroyed]

    @pytest.mark.parametrize("message", [OTHER_REALM, QUOTA_RANGE])
    def test_refused_create_removes_nothing(self, message):
        array = self._array()
        array.refuse["post_buckets"] = message
        module = _module(eradication_mode="retention-based")
        _run(module, array)
        assert _failure(module) == (
            "Object Store Bucket foo creation failed. Error: " + message
        )
        assert [kind for kind, name, body in array.writes] == ["POST"]

    @pytest.mark.parametrize(
        "params",
        [
            {"eradication_mode": "retention-based"},
            {"retention_mode": "governance", "default_retention": "7"},
            {"object_lock_enabled": True},
        ],
    )
    def test_bucket_that_existed_is_never_removed(self, params):
        array = _twins()
        array.strict = True
        module = _module(**params)
        _run(module, array)
        assert "Error: " in _failure(module)
        assert "changed" not in module.fail_json.call_args[1]
        assert [body for body in array.sent("PATCH") if body.get("destroyed")] == []
        assert array.sent("DELETE") == []
        assert array.bucket("foo").destroyed is False

    def test_accepted_settings_are_sent_as_before(self):
        array = self._array()
        params = dict(
            versioning="enabled",
            object_lock_enabled=True,
            retention_mode="governance",
            default_retention="7",
            eradication_mode="retention-based",
            block_public_access=True,
        )
        module = _module(**params)
        _run(module, array)
        assert _changed(module) is True
        assert [kind for kind, name, body in array.writes] == [
            "POST",
            "PATCH",
            "PATCH",
            "PATCH",
        ]
        assert array.bucket("foo").destroyed is False


class TestAccountWithBlanks:
    """A bucket is created in the account of the name without its blanks.

    The array reads an account name without the blanks around it, so a task
    with such a name finds the account and manages an existing bucket of
    it. It takes the account of a new bucket as it is sent, so the name is
    sent without the blanks and the same task creates the bucket as well.
    """

    @staticmethod
    def _array():
        return _Array(accounts=[_account("bar"), _account("tenant1::bar")])

    @pytest.mark.parametrize(
        "name,account,sent",
        [
            ("foo", " bar ", "bar"),
            ("foo", "bar ", "bar"),
            ("foo", " BAR", "BAR"),
            ("tenant1::foo", " tenant1::bar ", "tenant1::bar"),
        ],
    )
    def test_new_bucket_of_an_account_with_blanks_is_created(self, name, account, sent):
        array = self._array()
        module = _module(name=name, account=account, quota="1G")
        _run(module, array)
        assert _changed(module) is True
        assert array.sent("POST")[0]["account"] == {"name": sent}
        assert array.bucket(name).account.name == sent.lower()
        # and the same task manages the bucket it created
        again = _module(name=name, account=account, quota="1G")
        _run(again, array)
        assert _changed(again) is False
        changed = _module(name=name, account=account, quota="2G")
        _run(changed, array)
        assert _changed(changed) is True
        assert array.bucket(name).quota_limit == 2 * GIB

    def test_array_takes_the_account_of_a_new_bucket_as_it_is_sent(self):
        array = self._array()
        res = array.client.post_buckets(
            names=["foo"], bucket={"account": {"name": " bar "}}
        )
        assert _error_message(res) == NO_ACCOUNT
        assert array.buckets == {}

    @pytest.mark.parametrize("account", [" bar ", "bar"])
    def test_check_mode_reports_the_bucket_a_real_run_creates(self, account):
        results = []
        for check_mode in (True, False):
            module = _module(check_mode=check_mode, account=account)
            _run(module, self._array())
            results.append(_changed(module))
        assert results == [True, True]

    @pytest.mark.parametrize("account", ["bar", "BAR", "Bar"])
    def test_name_without_blanks_is_sent_as_it_is_given(self, account):
        array = self._array()
        module = _module(account=account)
        _run(module, array)
        assert _changed(module) is True
        assert array.sent("POST") == [
            {"account": {"name": account}, "bucket_type": "multi-site-writable"}
        ]

    @pytest.mark.parametrize(
        "api_version,body",
        [
            ("2.7", {"account": {"name": "bar"}, "bucket_type": "classic"}),
            ("2.4", {"account": {"name": "bar"}}),
        ],
    )
    def test_older_rest_versions_send_the_name_without_blanks_as_well(
        self, api_version, body
    ):
        array = self._array()
        module = _module(account=" bar ")
        _run(module, array, api_version=api_version)
        assert _changed(module) is True
        assert array.sent("POST") == [body]

    @pytest.mark.parametrize("account", [" bar,", " ba* ", " bar , other "])
    def test_list_or_pattern_with_blanks_is_still_refused(self, account):
        array = self._array()
        module = _module(account=account)
        _run(module, array)
        assert "Object Store Account" in _failure(module)
        array.login.assert_not_called()

    def test_missing_account_with_blanks_still_fails(self):
        array = self._array()
        module = _module(account=" nope ")
        _run(module, array)
        assert _failure(module) == "Object Store Account  nope  does not exist."
        assert array.writes == []
