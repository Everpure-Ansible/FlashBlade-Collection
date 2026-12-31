# Copyright: (c) 2026, Everpure Ansible Team <pure-ansible-team@everpuredata.com>
# GNU General Public License v3.0+ (see COPYING.GPLv3 or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Unit tests for purefb_lifecycle module."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import sys
import multiprocessing
import ctypes
from fnmatch import fnmatch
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

# Bind the real time helpers so that the durations under test are converted
# for real, not by a MagicMock that accepts anything.
from plugins.module_utils import time_utils as _real_time_utils

sys.modules[
    "ansible_collections.everpure.flashblade.plugins.module_utils.time_utils"
] = _real_time_utils

from plugins.module_utils.common import (
    context_not_in_fleet as real_context_not_in_fleet,
)
from plugins.module_utils.version import LooseVersion as RealLooseVersion
import plugins.modules.purefb_lifecycle as lifecycle
from plugins.modules.purefb_lifecycle import main

MOD = "plugins.modules.purefb_lifecycle"
DAY = 86400000
# 2031-01-01 as the module sends it
DATE_2031 = 1924992000000

# The messages of Purity//FB 4.8.8
NO_BUCKET = "Bucket does not exist."
NO_MATCH = "Bucket was not found."
NO_REALM = "Realm does not exist."
NO_REALM_MATCH = "Realm was not found."
NO_RULE = "Lifecycle rule does not exist."
NO_SUCH_BUCKET = (
    "The specified bucket does not exist. (Service: Amazon S3; Status Code: 404; "
    "Error Code: NoSuchBucket; Request ID: null; S3 Extended Request ID: null; "
    "Proxy: null)"
)
ZERO_PREVIOUS = (
    "'NoncurrentDays' for NoncurrentVersionExpiration action must be a positive "
    "integer (Service: Amazon S3; Status Code: 400; Error Code: InvalidArgument; "
    "Request ID: null; S3 Extended Request ID: null; Proxy: null)"
)
BOTH_CURRENT = (
    '"Keep Current Version For" value and "Keep Current Version Until" value '
    "are mutual exclusive."
)
NOTHING_SET = (
    'At least one of "Keep Current Version For" value, "Keep Current Version '
    'Until" value, "Keep Previous Version For" value or "Abort Incomplete '
    'Multipart Uploads" value must be specified.'
)
MANY_NAMES = "Cannot process more than one name at a time."
NO_NAME = "Missing or invalid parameter."
BAD_RULE_NAME = (
    "The lifecycle rule's name is not in the right format. It should be in the "
    "format <bucket_name>/<rule_id>."
)
REFUSED = "Operation not permitted."
# What every request answers for a context that names no array of the fleet
NOT_IN_FLEET = "Cannot find array in fleet"

SETTINGS = (
    "keep_previous_version_for",
    "keep_current_version_for",
    "keep_current_version_until",
    "abort_incomplete_multipart_uploads_after",
    "prefix",
    "enabled",
)


class _Body(dict):
    """Stand-in for an SDK request model.

    Keeps what it was given and, like the SDK models, reads a field that was
    not set as None.
    """

    def __getattr__(self, item):
        return self.get(item)


def _sent(body):
    """What the SDK puts into the request: fields that are None are left out"""
    return {key: value for key, value in body.items() if value is not None}


def _response(status_code=200, items=None, error=None):
    errors = [SimpleNamespace(message=error)] if error else []
    return SimpleNamespace(status_code=status_code, items=items or [], errors=errors)


def _error_message(res, default="Unknown error"):
    """The real get_error_message of module_utils.common"""
    if getattr(res, "errors", None):
        return res.errors[0].message
    return default


class _Array:
    """A small stateful stand-in for the array.

    It answers the bucket and lifecycle rule requests the way Purity//FB 4.8.8
    does: a bucket name is a pattern and is matched whatever its letter case,
    a name without a bucket is answered with "does not exist" and a pattern
    without one with "was not found", a comma separates names, a blank
    around a bucket name is dropped and a blank name is refused, a rule name
    is matched exactly, a rule is changed only under the stored spelling of
    its bucket name, the rules of a destroyed bucket are hidden, a zero for
    the previous versions is refused on create, a duration and a date for
    current versions exclude each other, a zero removes a duration or a date
    and an empty string removes the prefix on update, and a rule that would
    have no duration and no date is refused on create and on update. A
    setting the rule does not have is read back as None. POST, PATCH and
    DELETE change the state so that a later GET reads it back. refuse maps a
    method name to the message of a refused request.
    realm is the realm of a realm-scoped administrator: the array shows it
    only the buckets of that realm and answers every other bucket the way it
    answers a name without a bucket.
    The realms are the ones the bucket names hold, the ones in realms, which
    have no bucket, and the ones in destroyed_realms. A realm is read whatever
    the letter case of its name: a realm outside the scope of the identity,
    destroyed or not, is answered with nothing, and a name that is no realm
    with "does not exist".
    """

    def __init__(
        self,
        buckets=("bkt",),
        destroyed=(),
        rules=None,
        fleet=False,
        realm=None,
        realms=(),
        destroyed_realms=(),
    ):
        self.realm = realm
        self.buckets = {
            name: SimpleNamespace(name=name, destroyed=name in destroyed)
            for name in buckets
        }
        names = [name.split("::", 1)[0] for name in buckets if "::" in name]
        self.realms = {
            name: SimpleNamespace(name=name, destroyed=name in destroyed_realms)
            for name in names + list(realms) + list(destroyed_realms)
        }
        self.rules = {}
        for name, settings in (rules or {}).items():
            self.add_rule(name, **settings)
        self.refuse = {}
        self.fleet = fleet
        blade = Mock()
        blade.get_fleets = Mock(side_effect=self._get_fleets)
        blade.get_arrays = Mock(side_effect=self._get_arrays)
        blade.get_buckets = Mock(side_effect=self._get_buckets)
        blade.get_realms = Mock(side_effect=self._get_realms)
        blade.get_lifecycle_rules = Mock(side_effect=self._get_rules)
        blade.post_lifecycle_rules = Mock(side_effect=self._post)
        blade.patch_lifecycle_rules = Mock(side_effect=self._patch)
        blade.delete_lifecycle_rules = Mock(side_effect=self._delete)
        self.blade = blade
        # stands in for get_system
        self.login = Mock(return_value=blade)

    def add_rule(self, name, **settings):
        """Store a rule as the array returns it; a setting not given is None"""
        bucket, rule_id = name.split("/", 1)
        rule = SimpleNamespace(
            name=name,
            rule_id=rule_id,
            bucket=SimpleNamespace(name=bucket, resource_type="buckets"),
            cleanup_expired_object_delete_marker=True,
        )
        for setting in SETTINGS:
            setattr(rule, setting, settings.get(setting))
        if rule.enabled is None:
            rule.enabled = True
        self.rules[name] = rule
        return rule

    def writes(self):
        """The number of requests that change the array"""
        return (
            self.blade.post_lifecycle_rules.call_count
            + self.blade.patch_lifecycle_rules.call_count
            + self.blade.delete_lifecycle_rules.call_count
        )

    def _shown(self, stored):
        """Whether the identity of the task is shown the bucket"""
        if self.realm is None:
            return True
        return stored.lower().startswith(self.realm.lower() + "::")

    def _bucket(self, name):
        for stored, bucket in self.buckets.items():
            if stored.lower() == name.lower() and self._shown(stored):
                return bucket
        return None

    def _rule(self, name):
        """Return (rule, None) or (None, the message of the array)"""
        bucket_name, sep, rule_id = name.partition("/")
        if not sep or not rule_id:
            return None, BAD_RULE_NAME
        bucket = self._bucket(bucket_name)
        if bucket is None:
            return None, NO_BUCKET
        if bucket.destroyed:
            return None, NO_RULE
        rule = self.rules.get(bucket.name + "/" + rule_id)
        if rule is None:
            return None, NO_RULE
        return rule, None

    def _get_fleets(self, **kwargs):
        if "get_fleets" in self.refuse:
            return _response(403, error=self.refuse["get_fleets"])
        return _response(items=[SimpleNamespace(name="fleet1")] if self.fleet else [])

    def _get_arrays(self, **kwargs):
        return _response(items=[SimpleNamespace(name="array1")])

    def _get_buckets(self, names=None, **kwargs):
        if "get_buckets" in self.refuse:
            return _response(403, error=self.refuse["get_buckets"])
        found = []
        for wanted in ",".join(names).split(","):
            if not wanted.strip():
                return _response(400, error=NO_NAME)
            matches = [
                bucket
                for stored, bucket in self.buckets.items()
                if fnmatch(stored.lower(), wanted.strip().lower())
                and self._shown(stored)
            ]
            if not matches:
                return _response(400, error=NO_MATCH if "*" in wanted else NO_BUCKET)
            found.extend(matches)
        return _response(items=found)

    def _get_realms(self, names=None, **kwargs):
        if "get_realms" in self.refuse:
            return _response(403, error=self.refuse["get_realms"])
        found = []
        for wanted in ",".join(names).split(","):
            matches = [
                realm
                for stored, realm in self.realms.items()
                if fnmatch(stored.lower(), wanted.strip().lower())
            ]
            if not matches:
                return _response(
                    400, error=NO_REALM_MATCH if "*" in wanted else NO_REALM
                )
            found.extend(
                realm
                for realm in matches
                if self.realm is None or realm.name.lower() == self.realm.lower()
            )
        return _response(items=found)

    def _get_rules(self, names=None, **kwargs):
        if "get_lifecycle_rules" in self.refuse:
            return _response(403, error=self.refuse["get_lifecycle_rules"])
        found = []
        for wanted in self._elements(names):
            rule, error = self._rule(wanted)
            if rule is None:
                return _response(400, error=error)
            found.append(rule)
        return _response(items=found)

    @staticmethod
    def _elements(names):
        """The names of a request for rules: a comma separates them, an empty
        one is dropped and the blanks around each are ignored
        """
        wanted = [name.strip() for name in ",".join(names).split(",") if name.strip()]
        # a request without any name is answered for an empty name
        return wanted or [""]

    def _post(self, rule=None, **kwargs):
        if "post_lifecycle_rules" in self.refuse:
            return _response(400, error=self.refuse["post_lifecycle_rules"])
        bucket = self._bucket(rule["bucket"]["name"])
        if bucket is None or bucket.destroyed:
            return _response(400, error=NO_SUCH_BUCKET)
        if not any(rule.get(key) for key in SETTINGS[:4]):
            return _response(400, error=NOTHING_SET)
        if rule.get("keep_previous_version_for") == 0:
            return _response(400, error=ZERO_PREVIOUS)
        if rule.get("keep_current_version_for") and rule.get(
            "keep_current_version_until"
        ):
            return _response(400, error=BOTH_CURRENT)
        settings = {key: rule.get(key) or None for key in SETTINGS}
        self.add_rule(bucket.name + "/" + rule["rule_id"], **settings)
        return _response()

    def _patch(self, names=None, lifecycle=None, **kwargs):
        if "patch_lifecycle_rules" in self.refuse:
            return _response(400, error=self.refuse["patch_lifecycle_rules"])
        if len(",".join(names).split(",")) > 1:
            return _response(400, error=MANY_NAMES)
        rule, error = self._rule(names[0])
        if rule is None:
            return _response(400, error=error)
        if rule.name != names[0]:
            return _response(400, error=NO_RULE)
        merged = {key: getattr(rule, key) for key in SETTINGS}
        for key in SETTINGS:
            value = lifecycle.get(key)
            if value is None:
                continue
            # a zero removes a duration or a date, an empty string the prefix
            merged[key] = value if (value or key == "enabled") else None
        if merged["keep_current_version_for"] and merged["keep_current_version_until"]:
            return _response(400, error=BOTH_CURRENT)
        if not any(merged[key] for key in SETTINGS[:4]):
            return _response(400, error=NOTHING_SET)
        for key, value in merged.items():
            setattr(rule, key, value)
        return _response()

    def _delete(self, names=None, **kwargs):
        if "delete_lifecycle_rules" in self.refuse:
            return _response(400, error=self.refuse["delete_lifecycle_rules"])
        # the array deletes the first rule of a list of names and ignores the rest
        rule, error = self._rule(self._elements(names)[0])
        if rule is None:
            return _response(400, error=error)
        del self.rules[rule.name]
        return _response()


def _params(**overrides):
    params = {
        "state": "present",
        "enabled": True,
        "bucket": "bkt",
        "name": "rule1",
        "prefix": None,
        "keep_previous_for": None,
        "keep_current_for": None,
        "keep_current_until": None,
        "abort_uploads_after": None,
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
    module.warn = Mock()
    return module


def _helpers(api_version="2.30"):
    """Patch the mocked shared helpers of the module with working ones"""
    return patch.multiple(
        MOD,
        get_rest_api_version=Mock(return_value=api_version),
        get_error_message=_error_message,
        context_not_in_fleet=real_context_not_in_fleet,
        LooseVersion=RealLooseVersion,
        LifecycleRulePost=_Body,
        LifecycleRulePatch=_Body,
        ReferenceWritable=_Body,
        HAS_PYPURECLIENT=True,
    )


def _run(array, check_mode=False, api_version="2.30", **params):
    """Run main() against the array stand-in and return the module"""
    module = _module(check_mode=check_mode, **params)
    with _helpers(api_version), patch(
        MOD + ".AnsibleModule", return_value=module
    ), patch(MOD + ".get_system", array.login):
        with pytest.raises(SystemExit):
            main()
    return module


def _changed(module):
    assert not module.fail_json.called, module.fail_json.call_args
    return module.exit_json.call_args[1]["changed"]


def _unchanged_message(module):
    """The message of a task that ended unchanged, None when it gave none"""
    assert not module.fail_json.called, module.fail_json.call_args
    result = module.exit_json.call_args[1]
    assert result["changed"] is False
    assert sorted(result) in (["changed"], ["changed", "msg"])
    return result.get("msg")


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


def _pattern_failure(bucket):
    return (
        "Specified bucket {0} does not exist: the array read the name as a "
        "pattern. Give the name of one bucket.".format(bucket)
    )


def _failure(module):
    assert module.fail_json.called, "the task did not fail"
    return module.fail_json.call_args[1]["msg"]


def _post_body(array):
    return _sent(array.blade.post_lifecycle_rules.call_args[1]["rule"])


def _patch_body(array):
    return _sent(array.blade.patch_lifecycle_rules.call_args[1]["lifecycle"])


class TestHelpers:
    """The private helpers"""

    def test_context_kwargs_without_context(self):
        with _helpers():
            assert lifecycle._context_kwargs(_module(), "2.30") == {}

    def test_context_kwargs_with_context(self):
        with _helpers():
            assert lifecycle._context_kwargs(_module(context="array2"), "2.30") == {
                "context_names": ["array2"]
            }

    def test_context_kwargs_before_fleets(self):
        with _helpers():
            assert lifecycle._context_kwargs(_module(context="array2"), "2.16") == {}

    @pytest.mark.parametrize(
        "value, expected",
        [
            ("2d", 2 * DAY),
            ("1w", 7 * DAY),
            ("2D", 2 * DAY),
            (None, None),
            ("", None),
            ("0d", None),
            ("0w", None),
        ],
    )
    def test_duration(self, value, expected):
        module = _module(keep_current_for=value)
        assert lifecycle._duration(module, "keep_current_for") == expected

    @pytest.mark.parametrize(
        "value, current, expected",
        [
            (None, 2 * DAY, 2 * DAY),
            (None, None, None),
            ("", 2 * DAY, 2 * DAY),
            ("3d", 2 * DAY, 3 * DAY),
            ("3d", None, 3 * DAY),
            ("0d", 2 * DAY, 0),
            ("0w", 2 * DAY, 0),
            ("0d", None, None),
        ],
    )
    def test_wanted_duration(self, value, current, expected):
        module = _module(keep_current_for=value)
        wanted = lifecycle._wanted_duration(module, "keep_current_for", current)
        assert wanted == expected
        assert type(wanted) is type(expected)

    @pytest.mark.parametrize("value", [None, "", "2d", "1w", "2D", "3W", "0d"])
    def test_check_duration_accepts_days_and_weeks(self, value):
        module = _module(keep_current_for=value)
        lifecycle._check_duration(module, "keep_current_for")
        module.fail_json.assert_not_called()

    def test_check_one_name_refuses_a_comma(self):
        module = _module(name="rule1,bkt2/rule1")
        with pytest.raises(SystemExit):
            lifecycle._check_one_name(module, "name", "lifecycle rule")
        msg = module.fail_json.call_args[1]["msg"]
        assert "name rule1,bkt2/rule1 holds a comma" in msg
        assert "one lifecycle rule" in msg

    def test_check_one_name_accepts_one_name(self):
        module = _module(bucket="realm1::bkt")
        lifecycle._check_one_name(module, "bucket", "bucket")
        module.fail_json.assert_not_called()


class TestGetBucket:
    """The bucket look-up takes the bucket that has the name asked for"""

    def _get(self, array, api_version="2.30", **params):
        module = _module(**params)
        with _helpers(api_version):
            return module, lifecycle._get_bucket(module, array.blade, api_version)

    def test_found(self):
        array = _Array(buckets=("bkt", "realm1::bkt"))
        module, bucket = self._get(array, bucket="realm1::bkt")
        assert bucket.name == "realm1::bkt"
        array.blade.get_buckets.assert_called_once_with(names=["realm1::bkt"])

    def test_found_in_another_letter_case(self):
        array = _Array(buckets=("bkt", "realm1::bkt"))
        module, bucket = self._get(array, bucket="REALM1::BKT")
        assert bucket.name == "realm1::bkt"

    def test_missing_is_none(self):
        array = _Array(buckets=("bkt",))
        module, bucket = self._get(array, bucket="realm1::bkt")
        assert bucket is None
        module.fail_json.assert_not_called()

    def _refused(self, array, **params):
        module = _module(**params)
        with _helpers(), pytest.raises(SystemExit):
            lifecycle._get_bucket(module, array.blade, "2.30")
        return module.fail_json.call_args[1]["msg"]

    def test_pattern_is_not_a_bucket(self):
        """The array answers a pattern with the buckets it matches"""
        array = _Array(buckets=("bkt", "bkt2"))
        assert self._refused(array, bucket="bk*") == _pattern_failure("bk*")

    def test_pattern_that_matches_one_bucket_is_not_that_bucket(self):
        array = _Array(buckets=("bkt", "realm1::other"))
        assert self._refused(array, bucket="bk*") == _pattern_failure("bk*")

    def test_pattern_without_a_match_is_not_a_missing_bucket(self):
        array = _Array(buckets=("bkt",))
        assert self._refused(array, bucket="zz*") == (
            "Failed to read bucket zz*. Error: Bucket was not found."
        )

    def test_empty_answer_is_not_a_missing_bucket(self):
        """Only the words of the array make a bucket a missing one"""
        array = _Array()
        array.blade.get_buckets = Mock(return_value=_response(200, items=[]))
        assert self._refused(array) == _pattern_failure("bkt")

    def test_refused_read_is_reported(self):
        array = _Array()
        array.refuse["get_buckets"] = REFUSED
        module = _module()
        with _helpers(), pytest.raises(SystemExit):
            lifecycle._get_bucket(module, array.blade, "2.30")
        assert module.fail_json.call_args[1]["msg"] == (
            "Failed to read bucket bkt. Error: Operation not permitted."
        )

    def test_context_is_passed(self):
        array = _Array()
        module, bucket = self._get(array, context="array2")
        assert bucket.name == "bkt"
        array.blade.get_buckets.assert_called_once_with(
            names=["bkt"], context_names=["array2"]
        )


class TestGetRule:
    """The rule look-up"""

    def _get(self, array, api_version="2.30", **params):
        module = _module(**params)
        with _helpers(api_version):
            return module, lifecycle._get_rule(module, array.blade, api_version)

    def test_found_in_a_realm(self):
        array = _Array(
            buckets=("bkt", "realm1::bkt"),
            rules={
                "bkt/rule1": {"keep_previous_version_for": 9 * DAY},
                "realm1::bkt/rule1": {"keep_previous_version_for": 2 * DAY},
            },
        )
        module, rule = self._get(array, bucket="realm1::bkt")
        assert rule.name == "realm1::bkt/rule1"
        assert rule.keep_previous_version_for == 2 * DAY
        array.blade.get_lifecycle_rules.assert_called_once_with(
            names=["realm1::bkt/rule1"]
        )

    def test_missing_is_none(self):
        array = _Array()
        module, rule = self._get(array)
        assert rule is None
        module.fail_json.assert_not_called()

    def test_rule_names_differ_by_letter_case(self):
        array = _Array(rules={"bkt/rule1": {"keep_previous_version_for": DAY}})
        module, rule = self._get(array, name="RULE1")
        assert rule is None

    def test_empty_answer_is_none(self):
        array = _Array()
        array.blade.get_lifecycle_rules = Mock(return_value=_response(200, items=[]))
        module, rule = self._get(array)
        assert rule is None

    def test_refused_read_is_reported(self):
        array = _Array()
        array.refuse["get_lifecycle_rules"] = REFUSED
        module = _module(bucket="realm1::bkt")
        with _helpers(), pytest.raises(SystemExit):
            lifecycle._get_rule(module, array.blade, "2.30")
        assert module.fail_json.call_args[1]["msg"] == (
            "Failed to read lifecycle rule rule1 for bucket realm1::bkt. "
            "Error: Operation not permitted."
        )

    def test_context_is_passed(self):
        array = _Array(rules={"bkt/rule1": {"keep_previous_version_for": DAY}})
        module, rule = self._get(array, context="array2")
        assert rule.name == "bkt/rule1"
        array.blade.get_lifecycle_rules.assert_called_once_with(
            names=["bkt/rule1"], context_names=["array2"]
        )


class TestCreate:
    """A rule is created with the settings the task names, and no others"""

    def test_keep_current_for_alone_in_a_realm(self):
        array = _Array(buckets=("bkt", "realm1::bkt"))
        params = {"bucket": "realm1::bkt", "keep_current_for": "7d"}
        assert _changed(_run(array, **params)) is True
        assert _post_body(array) == {
            "bucket": {"name": "realm1::bkt"},
            "rule_id": "rule1",
            "keep_current_version_for": 7 * DAY,
        }
        assert array.rules["realm1::bkt/rule1"].keep_current_version_for == 7 * DAY
        assert "bkt/rule1" not in array.rules
        assert _changed(_run(array, **params)) is False
        assert array.writes() == 1

    def test_abort_uploads_after_alone(self):
        array = _Array()
        params = {"abort_uploads_after": "1d"}
        assert _changed(_run(array, **params)) is True
        assert _post_body(array) == {
            "bucket": {"name": "bkt"},
            "rule_id": "rule1",
            "abort_incomplete_multipart_uploads_after": DAY,
        }
        assert _changed(_run(array, **params)) is False
        assert array.writes() == 1

    def test_keep_current_until_alone(self):
        array = _Array(buckets=("realm1::bkt",))
        params = {"bucket": "realm1::bkt", "keep_current_until": "2031-01-01"}
        assert _changed(_run(array, **params)) is True
        assert _post_body(array) == {
            "bucket": {"name": "realm1::bkt"},
            "rule_id": "rule1",
            "keep_current_version_until": DATE_2031,
        }
        assert array.blade.post_lifecycle_rules.call_args[1]["confirm_date"] is True
        assert _changed(_run(array, **params)) is False
        assert array.writes() == 1

    def test_keep_previous_for_alone(self):
        array = _Array()
        params = {"keep_previous_for": "2d"}
        assert _changed(_run(array, **params)) is True
        assert _post_body(array) == {
            "bucket": {"name": "bkt"},
            "rule_id": "rule1",
            "keep_previous_version_for": 2 * DAY,
        }
        assert "confirm_date" not in array.blade.post_lifecycle_rules.call_args[1]
        assert _changed(_run(array, **params)) is False
        assert array.writes() == 1

    def test_every_setting(self):
        array = _Array()
        params = {
            "keep_previous_for": "2d",
            "keep_current_for": "1w",
            "abort_uploads_after": "1d",
            "prefix": "logs/",
        }
        assert _changed(_run(array, **params)) is True
        assert _post_body(array) == {
            "bucket": {"name": "bkt"},
            "rule_id": "rule1",
            "keep_previous_version_for": 2 * DAY,
            "keep_current_version_for": 7 * DAY,
            "abort_incomplete_multipart_uploads_after": DAY,
            "prefix": "logs/",
        }
        assert _changed(_run(array, **params)) is False

    def test_check_mode_sends_nothing(self):
        array = _Array(buckets=("realm1::bkt",))
        module = _run(
            array, check_mode=True, bucket="realm1::bkt", keep_current_for="7d"
        )
        assert _changed(module) is True
        assert array.writes() == 0
        assert not array.rules

    def test_no_duration_and_no_date_is_refused(self):
        array = _Array()
        module = _run(array, check_mode=True, prefix="logs/")
        assert "At least one parameter is required" in _failure(module)
        assert array.writes() == 0

    def test_created_disabled(self):
        array = _Array(buckets=("realm1::bkt",))
        params = {"bucket": "realm1::bkt", "keep_current_for": "3d", "enabled": False}
        assert _changed(_run(array, **params)) is True
        assert "enabled" not in _post_body(array)
        array.blade.patch_lifecycle_rules.assert_called_once()
        call = array.blade.patch_lifecycle_rules.call_args[1]
        assert call["names"] == ["realm1::bkt/rule1"]
        assert _sent(call["lifecycle"]) == {"enabled": False}
        assert array.rules["realm1::bkt/rule1"].enabled is False
        assert _changed(_run(array, **params)) is False
        assert array.writes() == 2

    def test_created_but_not_disabled_warns(self):
        array = _Array()
        array.refuse["patch_lifecycle_rules"] = REFUSED
        module = _run(array, keep_current_for="3d", enabled=False)
        assert _changed(module) is True
        module.warn.assert_called_once()

    def test_refused_create_is_reported(self):
        array = _Array()
        array.refuse["post_lifecycle_rules"] = REFUSED
        module = _run(array, keep_current_for="7d")
        assert _failure(module) == (
            "Failed to create lifecycle rule rule1 for bucket bkt. "
            "Error: Operation not permitted."
        )

    def test_context_is_passed(self):
        array = _Array()
        module = _run(array, keep_current_for="7d", context="array2")
        assert _changed(module) is True
        for method in ("get_buckets", "get_lifecycle_rules", "post_lifecycle_rules"):
            call = getattr(array.blade, method).call_args[1]
            assert call["context_names"] == ["array2"], method

    def test_context_is_left_out_before_fleets(self):
        """The name of the array itself: the task is carried out on it"""
        array = _Array()
        module = _run(
            array, api_version="2.16", keep_current_for="7d", context="array1"
        )
        assert _changed(module) is True
        array.blade.get_fleets.assert_not_called()
        for method in ("get_buckets", "get_lifecycle_rules", "post_lifecycle_rules"):
            assert "context_names" not in getattr(array.blade, method).call_args[1]

    def test_fleet_member_uses_its_own_name_as_context(self):
        array = _Array(fleet=True)
        module = _run(array, keep_current_for="7d")
        assert _changed(module) is True
        assert module.params["context"] == "array1"
        call = array.blade.post_lifecycle_rules.call_args[1]
        assert call["context_names"] == ["array1"]


class TestUpdate:
    """An existing rule is changed in the settings the task names"""

    @staticmethod
    def _array():
        return _Array(
            buckets=("bkt", "realm1::bkt", "realm2::bkt"),
            rules={
                "bkt/rule1": {"keep_previous_version_for": 9 * DAY},
                "realm1::bkt/rule1": {"keep_previous_version_for": 2 * DAY},
                "realm2::bkt/rule1": {"keep_previous_version_for": 5 * DAY},
            },
        )

    def test_same_values_change_nothing(self):
        array = self._array()
        module = _run(array, bucket="realm1::bkt", keep_previous_for="2d")
        assert _changed(module) is False
        assert array.writes() == 0

    def test_duration_in_a_realm_leaves_the_namesakes_alone(self):
        array = self._array()
        params = {"bucket": "realm1::bkt", "keep_previous_for": "3d"}
        assert _changed(_run(array, **params)) is True
        call = array.blade.patch_lifecycle_rules.call_args[1]
        assert call["names"] == ["realm1::bkt/rule1"]
        assert "confirm_date" not in call
        assert _sent(call["lifecycle"]) == {
            "keep_previous_version_for": 3 * DAY,
            "enabled": True,
        }
        assert array.rules["realm1::bkt/rule1"].keep_previous_version_for == 3 * DAY
        assert array.rules["bkt/rule1"].keep_previous_version_for == 9 * DAY
        assert array.rules["realm2::bkt/rule1"].keep_previous_version_for == 5 * DAY
        assert _changed(_run(array, **params)) is False
        assert array.writes() == 1

    def test_array_level_rule_leaves_the_realm_rule_alone(self):
        array = self._array()
        params = {"keep_previous_for": "4d"}
        assert _changed(_run(array, **params)) is True
        assert array.blade.patch_lifecycle_rules.call_args[1]["names"] == ["bkt/rule1"]
        assert array.rules["bkt/rule1"].keep_previous_version_for == 4 * DAY
        assert array.rules["realm1::bkt/rule1"].keep_previous_version_for == 2 * DAY
        assert _changed(_run(array, **params)) is False

    def test_check_mode_sends_nothing(self):
        array = self._array()
        module = _run(
            array, check_mode=True, bucket="realm1::bkt", keep_previous_for="3d"
        )
        assert _changed(module) is True
        assert array.writes() == 0

    def test_settings_not_named_are_kept(self):
        array = self._array()
        params = {
            "bucket": "realm1::bkt",
            "keep_current_for": "7d",
            "abort_uploads_after": "1d",
        }
        assert _changed(_run(array, **params)) is True
        assert _patch_body(array) == {
            "keep_previous_version_for": 2 * DAY,
            "keep_current_version_for": 7 * DAY,
            "abort_incomplete_multipart_uploads_after": DAY,
            "enabled": True,
        }
        assert _changed(_run(array, **params)) is False
        rule = array.rules["realm1::bkt/rule1"]
        assert rule.keep_previous_version_for == 2 * DAY
        assert rule.keep_current_version_for == 7 * DAY

    def test_prefix(self):
        array = self._array()
        params = {"bucket": "realm1::bkt", "prefix": "logs/"}
        assert _changed(_run(array, **params)) is True
        assert array.rules["realm1::bkt/rule1"].prefix == "logs/"
        assert _changed(_run(array, **params)) is False

    def test_disable_and_enable(self):
        array = self._array()
        params = {"bucket": "realm1::bkt", "enabled": False}
        assert _changed(_run(array, **params)) is True
        assert array.rules["realm1::bkt/rule1"].enabled is False
        assert _changed(_run(array, **params)) is False
        params["enabled"] = True
        assert _changed(_run(array, **params)) is True
        assert array.rules["realm1::bkt/rule1"].enabled is True
        assert _changed(_run(array, **params)) is False

    def test_date_takes_the_place_of_a_duration(self):
        array = _Array(
            buckets=("realm1::bkt",),
            rules={
                "realm1::bkt/rule1": {
                    "keep_previous_version_for": 2 * DAY,
                    "keep_current_version_for": 7 * DAY,
                }
            },
        )
        params = {"bucket": "realm1::bkt", "keep_current_until": "2031-01-01"}
        assert _changed(_run(array, check_mode=True, **params)) is True
        assert array.writes() == 0
        assert _changed(_run(array, **params)) is True
        call = array.blade.patch_lifecycle_rules.call_args[1]
        assert call["confirm_date"] is True
        assert _sent(call["lifecycle"]) == {
            "keep_previous_version_for": 2 * DAY,
            "keep_current_version_for": 0,
            "keep_current_version_until": DATE_2031,
            "enabled": True,
        }
        rule = array.rules["realm1::bkt/rule1"]
        assert rule.keep_current_version_for is None
        assert rule.keep_current_version_until == DATE_2031
        assert _changed(_run(array, **params)) is False
        assert array.writes() == 1

    def test_duration_takes_the_place_of_a_date(self):
        array = _Array(
            rules={"bkt/rule1": {"keep_current_version_until": DATE_2031}},
        )
        params = {"keep_current_for": "5d"}
        assert _changed(_run(array, check_mode=True, **params)) is True
        assert array.writes() == 0
        assert _changed(_run(array, **params)) is True
        call = array.blade.patch_lifecycle_rules.call_args[1]
        assert "confirm_date" not in call
        assert _sent(call["lifecycle"]) == {
            "keep_current_version_for": 5 * DAY,
            "keep_current_version_until": 0,
            "enabled": True,
        }
        rule = array.rules["bkt/rule1"]
        assert rule.keep_current_version_for == 5 * DAY
        assert rule.keep_current_version_until is None
        assert _changed(_run(array, **params)) is False
        assert array.writes() == 1

    def test_same_date_changes_nothing(self):
        array = _Array(
            rules={"bkt/rule1": {"keep_current_version_until": DATE_2031}},
        )
        module = _run(array, keep_current_until="2031-01-01")
        assert _changed(module) is False
        assert array.writes() == 0

    def test_other_setting_of_a_rule_with_a_date_confirms_the_date(self):
        array = _Array(
            rules={"bkt/rule1": {"keep_current_version_until": DATE_2031}},
        )
        assert _changed(_run(array, keep_previous_for="2d")) is True
        call = array.blade.patch_lifecycle_rules.call_args[1]
        assert call["confirm_date"] is True
        assert _sent(call["lifecycle"]) == {
            "keep_previous_version_for": 2 * DAY,
            "keep_current_version_until": DATE_2031,
            "enabled": True,
        }

    def test_refused_update_is_reported(self):
        array = self._array()
        array.refuse["patch_lifecycle_rules"] = REFUSED
        module = _run(array, bucket="realm1::bkt", keep_previous_for="3d")
        assert _failure(module) == (
            "Failed to update lifecycle rule rule1 for bucket realm1::bkt. "
            "Error: Operation not permitted."
        )

    def test_context_is_passed(self):
        array = self._array()
        module = _run(array, keep_previous_for="4d", context="array2")
        assert _changed(module) is True
        call = array.blade.patch_lifecycle_rules.call_args[1]
        assert call["context_names"] == ["array2"]


class TestRemoveSetting:
    """A zero duration and an empty prefix remove the setting from a rule"""

    OPTIONS = {
        "keep_previous_for": "keep_previous_version_for",
        "keep_current_for": "keep_current_version_for",
        "abort_uploads_after": "abort_incomplete_multipart_uploads_after",
    }

    @staticmethod
    def _array():
        return _Array(
            rules={
                "bkt/rule1": {
                    "keep_previous_version_for": 2 * DAY,
                    "keep_current_version_for": 7 * DAY,
                    "abort_incomplete_multipart_uploads_after": DAY,
                    "prefix": "logs/",
                },
                "bkt/rule2": {"keep_previous_version_for": 2 * DAY},
            },
        )

    @pytest.mark.parametrize("option", sorted(OPTIONS))
    @pytest.mark.parametrize("zero", ["0d", "0w", "0D"])
    def test_zero_removes_a_duration_once(self, option, zero):
        array = self._array()
        setting = self.OPTIONS[option]
        kept = {
            key: value
            for key, value in {
                "keep_previous_version_for": 2 * DAY,
                "keep_current_version_for": 7 * DAY,
                "abort_incomplete_multipart_uploads_after": DAY,
                "prefix": "logs/",
            }.items()
            if key != setting
        }
        params = {option: zero}
        assert _changed(_run(array, check_mode=True, **params)) is True
        assert array.writes() == 0
        assert _changed(_run(array, **params)) is True
        call = array.blade.patch_lifecycle_rules.call_args[1]
        assert call["names"] == ["bkt/rule1"]
        assert "confirm_date" not in call
        assert _sent(call["lifecycle"]) == dict(kept, enabled=True, **{setting: 0})
        rule = array.rules["bkt/rule1"]
        assert getattr(rule, setting) is None
        for key, value in kept.items():
            assert getattr(rule, key) == value, key
        assert _changed(_run(array, check_mode=True, **params)) is False
        assert _changed(_run(array, **params)) is False
        assert array.writes() == 1

    @pytest.mark.parametrize("option", ["keep_current_for", "abort_uploads_after"])
    def test_zero_for_a_setting_the_rule_does_not_have_changes_nothing(self, option):
        array = self._array()
        params = {"name": "rule2", option: "0d"}
        assert _changed(_run(array, check_mode=True, **params)) is False
        assert _changed(_run(array, **params)) is False
        assert array.writes() == 0
        assert array.rules["bkt/rule2"].keep_previous_version_for == 2 * DAY

    def test_zero_for_a_setting_the_rule_does_not_have_is_not_sent(self):
        """Another change of the same task is sent without the zero"""
        array = self._array()
        params = {
            "name": "rule2",
            "keep_previous_for": "3d",
            "keep_current_for": "0d",
            "abort_uploads_after": "0d",
        }
        assert _changed(_run(array, **params)) is True
        assert _patch_body(array) == {
            "keep_previous_version_for": 3 * DAY,
            "enabled": True,
        }
        assert _changed(_run(array, **params)) is False
        assert array.writes() == 1

    def test_two_durations_removed_by_one_task(self):
        array = self._array()
        params = {"keep_previous_for": "0d", "abort_uploads_after": "0d"}
        assert _changed(_run(array, **params)) is True
        assert _patch_body(array) == {
            "keep_previous_version_for": 0,
            "keep_current_version_for": 7 * DAY,
            "abort_incomplete_multipart_uploads_after": 0,
            "prefix": "logs/",
            "enabled": True,
        }
        rule = array.rules["bkt/rule1"]
        assert rule.keep_previous_version_for is None
        assert rule.abort_incomplete_multipart_uploads_after is None
        assert rule.keep_current_version_for == 7 * DAY
        assert _changed(_run(array, **params)) is False
        assert array.writes() == 1

    def test_zero_for_current_versions_removes_a_date(self):
        """keep_current_for takes the place of a date, a zero leaves neither"""
        array = _Array(
            rules={
                "bkt/rule1": {
                    "keep_previous_version_for": 2 * DAY,
                    "keep_current_version_until": DATE_2031,
                }
            },
        )
        params = {"keep_current_for": "0d"}
        assert _changed(_run(array, check_mode=True, **params)) is True
        assert array.writes() == 0
        assert _changed(_run(array, **params)) is True
        call = array.blade.patch_lifecycle_rules.call_args[1]
        assert "confirm_date" not in call
        assert _sent(call["lifecycle"]) == {
            "keep_previous_version_for": 2 * DAY,
            "keep_current_version_until": 0,
            "enabled": True,
        }
        rule = array.rules["bkt/rule1"]
        assert rule.keep_current_version_until is None
        assert rule.keep_current_version_for is None
        assert rule.keep_previous_version_for == 2 * DAY
        assert _changed(_run(array, **params)) is False
        assert array.writes() == 1

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "settings, params",
        [
            ({"keep_previous_version_for": 2 * DAY}, {"keep_previous_for": "0d"}),
            ({"keep_current_version_for": 3 * DAY}, {"keep_current_for": "0d"}),
            (
                {"abort_incomplete_multipart_uploads_after": DAY, "prefix": "logs/"},
                {"abort_uploads_after": "0d"},
            ),
            ({"keep_current_version_until": DATE_2031}, {"keep_current_for": "0d"}),
            ({"keep_current_version_until": DATE_2031}, {"keep_current_until": ""}),
            (
                {"keep_current_version_until": DATE_2031, "prefix": "logs/"},
                {"keep_current_until": "", "prefix": ""},
            ),
            (
                {
                    "keep_previous_version_for": 2 * DAY,
                    "keep_current_version_until": DATE_2031,
                },
                {"keep_previous_for": "0d", "keep_current_until": ""},
            ),
            (
                {
                    "keep_previous_version_for": 2 * DAY,
                    "keep_current_version_for": 3 * DAY,
                },
                {"keep_previous_for": "0d", "keep_current_for": "0d"},
            ),
        ],
    )
    def test_removing_the_last_duration_is_refused(self, settings, params, check_mode):
        array = _Array(buckets=("realm1::bkt",), rules={"realm1::bkt/rule1": settings})
        module = _run(array, check_mode=check_mode, bucket="REALM1::bkt", **params)
        assert _failure(module) == (
            "Lifecycle rule rule1 for bucket realm1::bkt would be left without a "
            "duration and without a date. A rule needs at least one of them, "
            "delete the rule with state=absent instead."
        )
        assert array.writes() == 0
        rule = array.rules["realm1::bkt/rule1"]
        for key, value in settings.items():
            assert getattr(rule, key) == value, key

    def test_last_duration_can_be_exchanged(self):
        """A rule keeps one setting when a task removes one and sets another"""
        array = _Array(rules={"bkt/rule1": {"keep_previous_version_for": 2 * DAY}})
        params = {"keep_previous_for": "0d", "abort_uploads_after": "1d"}
        assert _changed(_run(array, **params)) is True
        assert _patch_body(array) == {
            "keep_previous_version_for": 0,
            "abort_incomplete_multipart_uploads_after": DAY,
            "enabled": True,
        }
        assert _changed(_run(array, **params)) is False
        assert array.writes() == 1

    def test_empty_prefix_removes_the_prefix_once(self):
        array = self._array()
        params = {"prefix": ""}
        assert _changed(_run(array, check_mode=True, **params)) is True
        assert array.writes() == 0
        assert _changed(_run(array, **params)) is True
        assert _patch_body(array) == {
            "keep_previous_version_for": 2 * DAY,
            "keep_current_version_for": 7 * DAY,
            "abort_incomplete_multipart_uploads_after": DAY,
            "prefix": "",
            "enabled": True,
        }
        rule = array.rules["bkt/rule1"]
        assert rule.prefix is None
        assert rule.keep_previous_version_for == 2 * DAY
        assert rule.keep_current_version_for == 7 * DAY
        assert _changed(_run(array, check_mode=True, **params)) is False
        assert _changed(_run(array, **params)) is False
        assert array.writes() == 1

    def test_empty_prefix_on_a_rule_without_prefix_changes_nothing(self):
        array = self._array()
        module = _run(array, name="rule2", prefix="")
        assert _changed(module) is False
        assert array.writes() == 0

    def test_empty_prefix_is_not_sent_with_another_change(self):
        array = self._array()
        params = {"name": "rule2", "prefix": "", "keep_previous_for": "3d"}
        assert _changed(_run(array, **params)) is True
        assert _patch_body(array) == {
            "keep_previous_version_for": 3 * DAY,
            "enabled": True,
        }
        assert _changed(_run(array, **params)) is False

    def test_prefix_not_named_is_kept(self):
        array = self._array()
        params = {"keep_previous_for": "3d"}
        assert _changed(_run(array, **params)) is True
        assert _patch_body(array)["prefix"] == "logs/"
        assert array.rules["bkt/rule1"].prefix == "logs/"
        assert _changed(_run(array, **params)) is False

    def test_prefix_and_duration_removed_by_one_task(self):
        array = self._array()
        params = {"prefix": "", "keep_current_for": "0d"}
        assert _changed(_run(array, **params)) is True
        assert _patch_body(array) == {
            "keep_previous_version_for": 2 * DAY,
            "keep_current_version_for": 0,
            "abort_incomplete_multipart_uploads_after": DAY,
            "prefix": "",
            "enabled": True,
        }
        rule = array.rules["bkt/rule1"]
        assert rule.prefix is None
        assert rule.keep_current_version_for is None
        assert _changed(_run(array, **params)) is False
        assert array.writes() == 1

    def test_removed_settings_can_be_set_again(self):
        array = self._array()
        assert _changed(_run(array, prefix="", keep_previous_for="0d")) is True
        rule = array.rules["bkt/rule1"]
        assert rule.prefix is None
        assert rule.keep_previous_version_for is None
        params = {"prefix": "logs/", "keep_previous_for": "2d"}
        assert _changed(_run(array, **params)) is True
        assert rule.prefix == "logs/"
        assert rule.keep_previous_version_for == 2 * DAY
        assert _changed(_run(array, **params)) is False
        assert array.writes() == 2


class TestRemoveDate:
    """An empty keep_current_until removes the date from a rule"""

    @staticmethod
    def _array():
        return _Array(
            rules={
                "bkt/rule1": {
                    "keep_previous_version_for": 2 * DAY,
                    "keep_current_version_until": DATE_2031,
                    "prefix": "logs/",
                },
                "bkt/rule2": {
                    "keep_previous_version_for": 2 * DAY,
                    "keep_current_version_for": 7 * DAY,
                },
                "bkt/rule3": {"keep_current_version_until": DATE_2031},
            },
        )

    def test_empty_date_removes_the_date_once(self):
        array = self._array()
        params = {"keep_current_until": ""}
        assert _changed(_run(array, check_mode=True, **params)) is True
        assert array.writes() == 0
        assert _changed(_run(array, **params)) is True
        call = array.blade.patch_lifecycle_rules.call_args[1]
        assert call["names"] == ["bkt/rule1"]
        assert "confirm_date" not in call
        assert _sent(call["lifecycle"]) == {
            "keep_previous_version_for": 2 * DAY,
            "keep_current_version_until": 0,
            "prefix": "logs/",
            "enabled": True,
        }
        rule = array.rules["bkt/rule1"]
        assert rule.keep_current_version_until is None
        assert rule.keep_current_version_for is None
        assert rule.keep_previous_version_for == 2 * DAY
        assert rule.prefix == "logs/"
        assert _changed(_run(array, check_mode=True, **params)) is False
        assert _changed(_run(array, **params)) is False
        assert array.writes() == 1

    def test_empty_date_leaves_a_duration_for_current_versions(self):
        """A rule without a date is asked nothing, its duration is kept"""
        array = self._array()
        params = {"name": "rule2", "keep_current_until": ""}
        assert _changed(_run(array, check_mode=True, **params)) is False
        assert _changed(_run(array, **params)) is False
        assert array.writes() == 0
        assert array.rules["bkt/rule2"].keep_current_version_for == 7 * DAY

    def test_empty_date_is_not_sent_with_another_change(self):
        array = self._array()
        params = {"name": "rule2", "keep_current_until": "", "keep_previous_for": "3d"}
        assert _changed(_run(array, **params)) is True
        call = array.blade.patch_lifecycle_rules.call_args[1]
        assert "confirm_date" not in call
        assert _sent(call["lifecycle"]) == {
            "keep_previous_version_for": 3 * DAY,
            "keep_current_version_for": 7 * DAY,
            "enabled": True,
        }
        assert _changed(_run(array, **params)) is False
        assert array.writes() == 1

    def test_date_not_named_is_kept(self):
        array = self._array()
        params = {"keep_previous_for": "3d"}
        assert _changed(_run(array, **params)) is True
        call = array.blade.patch_lifecycle_rules.call_args[1]
        assert call["confirm_date"] is True
        assert _sent(call["lifecycle"])["keep_current_version_until"] == DATE_2031
        assert array.rules["bkt/rule1"].keep_current_version_until == DATE_2031
        assert _changed(_run(array, **params)) is False

    def test_only_an_empty_string_removes_the_date(self):
        """The first day of the epoch is sent as 0 and is not an empty date"""
        array = self._array()
        module = _run(array, keep_current_until="1970-01-01")
        assert _changed(module) is False
        assert array.writes() == 0
        assert array.rules["bkt/rule1"].keep_current_version_until == DATE_2031

    def test_date_and_prefix_removed_by_one_task(self):
        array = self._array()
        params = {"keep_current_until": "", "prefix": ""}
        assert _changed(_run(array, **params)) is True
        assert _patch_body(array) == {
            "keep_previous_version_for": 2 * DAY,
            "keep_current_version_until": 0,
            "prefix": "",
            "enabled": True,
        }
        rule = array.rules["bkt/rule1"]
        assert rule.keep_current_version_until is None
        assert rule.prefix is None
        assert _changed(_run(array, **params)) is False
        assert array.writes() == 1

    def test_last_date_can_be_exchanged_for_a_duration(self):
        """A rule keeps one setting when a task removes the date and sets another"""
        array = self._array()
        params = {"name": "rule3", "keep_current_until": "", "keep_previous_for": "2d"}
        assert _changed(_run(array, check_mode=True, **params)) is True
        assert array.writes() == 0
        assert _changed(_run(array, **params)) is True
        assert _patch_body(array) == {
            "keep_previous_version_for": 2 * DAY,
            "keep_current_version_until": 0,
            "enabled": True,
        }
        rule = array.rules["bkt/rule3"]
        assert rule.keep_current_version_until is None
        assert rule.keep_previous_version_for == 2 * DAY
        assert _changed(_run(array, **params)) is False
        assert array.writes() == 1

    def test_removed_date_can_be_set_again(self):
        array = self._array()
        assert _changed(_run(array, keep_current_until="")) is True
        rule = array.rules["bkt/rule1"]
        assert rule.keep_current_version_until is None
        params = {"keep_current_until": "2031-01-01"}
        assert _changed(_run(array, **params)) is True
        assert array.blade.patch_lifecycle_rules.call_args[1]["confirm_date"] is True
        assert rule.keep_current_version_until == DATE_2031
        assert _changed(_run(array, **params)) is False
        assert array.writes() == 2

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "params",
        [
            {"keep_current_until": ""},
            {"keep_current_until": "", "prefix": "logs/"},
            {"keep_current_until": "", "keep_previous_for": "0d"},
        ],
    )
    def test_new_rule_with_nothing_but_an_empty_date_is_refused(
        self, params, check_mode
    ):
        array = _Array()
        module = _run(array, check_mode=check_mode, **params)
        assert _failure(module) == (
            "At least one parameter is required to create a new lifecycle rule"
        )
        assert array.writes() == 0
        assert not array.rules

    def test_empty_date_is_left_out_of_a_new_rule(self):
        """The request holds no date, the SDK refuses one that is no number"""
        array = _Array()
        params = {"keep_current_until": "", "keep_previous_for": "2d"}
        assert _changed(_run(array, check_mode=True, **params)) is True
        assert array.writes() == 0
        assert _changed(_run(array, **params)) is True
        call = array.blade.post_lifecycle_rules.call_args[1]
        assert "confirm_date" not in call
        assert call["rule"]["keep_current_version_until"] is None
        assert _post_body(array) == {
            "bucket": {"name": "bkt"},
            "rule_id": "rule1",
            "keep_previous_version_for": 2 * DAY,
        }
        rule = array.rules["bkt/rule1"]
        assert rule.keep_current_version_until is None
        assert rule.keep_previous_version_for == 2 * DAY
        assert _changed(_run(array, **params)) is False
        assert array.writes() == 1


class TestCreateWithZero:
    """A zero duration is a setting a new rule does not have"""

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "params",
        [
            {"keep_previous_for": "0d"},
            {"keep_current_for": "0d"},
            {"abort_uploads_after": "0w"},
            {
                "keep_previous_for": "0d",
                "keep_current_for": "0d",
                "abort_uploads_after": "0d",
                "prefix": "logs/",
            },
        ],
    )
    def test_nothing_but_zero_is_refused(self, params, check_mode):
        array = _Array()
        module = _run(array, check_mode=check_mode, **params)
        assert _failure(module) == (
            "At least one parameter is required to create a new lifecycle rule"
        )
        assert array.writes() == 0
        assert not array.rules

    def test_zero_is_left_out_of_a_new_rule(self):
        array = _Array()
        params = {
            "keep_previous_for": "0d",
            "keep_current_for": "7d",
            "abort_uploads_after": "0d",
        }
        assert _changed(_run(array, check_mode=True, **params)) is True
        assert array.writes() == 0
        assert _changed(_run(array, **params)) is True
        assert _post_body(array) == {
            "bucket": {"name": "bkt"},
            "rule_id": "rule1",
            "keep_current_version_for": 7 * DAY,
        }
        rule = array.rules["bkt/rule1"]
        assert rule.keep_previous_version_for is None
        assert rule.keep_current_version_for == 7 * DAY
        assert _changed(_run(array, **params)) is False
        assert array.writes() == 1

    def test_zero_next_to_a_date(self):
        array = _Array()
        params = {"keep_previous_for": "0d", "keep_current_until": "2031-01-01"}
        assert _changed(_run(array, **params)) is True
        assert _post_body(array) == {
            "bucket": {"name": "bkt"},
            "rule_id": "rule1",
            "keep_current_version_until": DATE_2031,
        }
        assert _changed(_run(array, **params)) is False
        assert array.writes() == 1

    def test_empty_prefix_on_a_new_rule(self):
        """An empty prefix is a rule without a prefix, read back as None"""
        array = _Array()
        params = {"keep_current_for": "3d", "prefix": ""}
        assert _changed(_run(array, **params)) is True
        assert array.rules["bkt/rule1"].prefix is None
        assert _changed(_run(array, **params)) is False
        assert array.writes() == 1


class TestDelete:
    """state=absent"""

    @staticmethod
    def _array():
        return _Array(
            buckets=("bkt", "realm1::bkt"),
            rules={
                "bkt/rule1": {"keep_previous_version_for": 9 * DAY},
                "realm1::bkt/rule1": {"keep_previous_version_for": 2 * DAY},
            },
        )

    def test_delete_in_a_realm_twice(self):
        array = self._array()
        params = {"bucket": "realm1::bkt", "state": "absent"}
        assert _changed(_run(array, **params)) is True
        array.blade.delete_lifecycle_rules.assert_called_once_with(
            names=["realm1::bkt/rule1"]
        )
        assert sorted(array.rules) == ["bkt/rule1"]
        assert _changed(_run(array, **params)) is False
        assert array.writes() == 1

    def test_delete_at_array_level_twice(self):
        array = self._array()
        params = {"state": "absent"}
        assert _changed(_run(array, **params)) is True
        assert sorted(array.rules) == ["realm1::bkt/rule1"]
        assert _changed(_run(array, **params)) is False

    def test_check_mode_sends_nothing(self):
        array = self._array()
        module = _run(array, check_mode=True, bucket="realm1::bkt", state="absent")
        assert _changed(module) is True
        assert array.writes() == 0
        assert len(array.rules) == 2

    def test_refused_delete_is_reported(self):
        array = self._array()
        array.refuse["delete_lifecycle_rules"] = REFUSED
        module = _run(array, state="absent")
        assert _failure(module) == (
            "Failed to delete lifecycle rule rule1 for bucket bkt. "
            "Error: Operation not permitted."
        )

    def test_context_is_passed(self):
        array = self._array()
        module = _run(array, state="absent", context="array2")
        assert _changed(module) is True
        array.blade.delete_lifecycle_rules.assert_called_once_with(
            names=["bkt/rule1"], context_names=["array2"]
        )


class TestAbsentIgnoresSettings:
    """state=absent does not use and does not check the settings of a rule"""

    SETTINGS = [
        {"keep_current_for": "d"},
        {"keep_previous_for": "w"},
        {"abort_uploads_after": "xd"},
        {"keep_previous_for": "-2d"},
        {"keep_current_for": "1.5d"},
        {"keep_previous_for": "3h"},
        {"abort_uploads_after": "30"},
        {"keep_current_until": "01/01/2031"},
        {"keep_current_until": "tomorrow"},
        {"keep_current_until": ""},
        {"keep_previous_for": "0d", "prefix": ""},
        {
            "keep_previous_for": "2d",
            "keep_current_until": "2031-01-01",
            "prefix": "logs/",
        },
        {
            "keep_previous_for": "d",
            "keep_current_for": "3h",
            "abort_uploads_after": "x",
            "keep_current_until": "x",
            "enabled": False,
        },
    ]

    @staticmethod
    def _array():
        return _Array(
            rules={
                "bkt/rule1": {
                    "keep_previous_version_for": 2 * DAY,
                    "keep_current_version_until": DATE_2031,
                    "prefix": "logs/",
                },
                "bkt/rule2": {"keep_previous_version_for": 5 * DAY},
            },
        )

    @pytest.mark.parametrize("settings", SETTINGS)
    def test_rule_is_deleted_once(self, settings):
        array = self._array()
        params = dict(settings, state="absent")
        module = _run(array, check_mode=True, **params)
        assert _changed(module) is True
        assert array.writes() == 0
        assert sorted(array.rules) == ["bkt/rule1", "bkt/rule2"]
        module = _run(array, **params)
        assert _changed(module) is True
        module.warn.assert_not_called()
        array.blade.delete_lifecycle_rules.assert_called_once_with(names=["bkt/rule1"])
        assert sorted(array.rules) == ["bkt/rule2"]
        assert _unchanged_message(_run(array, check_mode=True, **params)) is None
        assert _unchanged_message(_run(array, **params)) is None
        assert array.writes() == 1

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("settings", SETTINGS)
    def test_rule_that_does_not_exist_changes_nothing(self, settings, check_mode):
        array = self._array()
        module = _run(
            array, check_mode=check_mode, state="absent", name="rule9", **settings
        )
        assert _unchanged_message(module) is None
        assert array.writes() == 0
        assert sorted(array.rules) == ["bkt/rule1", "bkt/rule2"]

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("settings", SETTINGS)
    def test_bucket_that_does_not_exist_changes_nothing(self, settings, check_mode):
        array = self._array()
        module = _run(
            array, check_mode=check_mode, state="absent", bucket="bkt9", **settings
        )
        assert _unchanged_message(module) == (
            "The array reports that bucket bkt9 does not exist, so lifecycle "
            "rule rule1 is taken as absent."
        )
        assert array.writes() == 0

    def test_date_in_the_past_gives_no_warning(self):
        """The warning is about a rule that is created or changed"""
        array = self._array()
        module = _run(array, state="absent", keep_current_until="2020-01-01")
        assert _changed(module) is True
        module.warn.assert_not_called()
        assert sorted(array.rules) == ["bkt/rule2"]

    @pytest.mark.parametrize(
        "settings, message",
        [
            (
                {"keep_current_for": "d"},
                "'keep_current_for' format incorrect - specify a whole number of "
                "days or weeks, for example 30d or 2w",
            ),
            (
                {"keep_previous_for": "3h"},
                "'keep_previous_for' format incorrect - specify as 'd' or 'w'",
            ),
            (
                {"keep_current_until": "01/01/2031"},
                "Incorrect data format, should be YYYY-MM-DD",
            ),
        ],
    )
    def test_same_settings_are_still_checked_for_state_present(self, settings, message):
        array = self._array()
        module = _run(array, **settings)
        assert _failure(module) == message
        assert array.writes() == 0
        assert sorted(array.rules) == ["bkt/rule1", "bkt/rule2"]


class TestNames:
    """A task is about one rule of one bucket"""

    @staticmethod
    def _array():
        return _Array(
            buckets=("bkt", "bkt2", "realm1::bkt"),
            rules={
                "bkt/rule1": {"keep_previous_version_for": 2 * DAY},
                "bkt/rule2": {"keep_previous_version_for": 5 * DAY},
                "bkt2/rule1": {"keep_previous_version_for": 4 * DAY},
                "realm1::bkt/rule1": {"keep_previous_version_for": 3 * DAY},
            },
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_list_in_the_rule_name_is_refused(self, check_mode):
        array = self._array()
        module = _run(
            array,
            check_mode=check_mode,
            name="rule1,bkt2/rule1",
            keep_previous_for="30d",
        )
        assert "name rule1,bkt2/rule1 holds a comma" in _failure(module)
        module.warn.assert_not_called()
        array.login.assert_not_called()
        assert array.writes() == 0

    def test_list_of_buckets_is_refused(self):
        array = self._array()
        module = _run(
            array,
            check_mode=True,
            bucket="bkt,bkt2",
            keep_previous_for="30d",
        )
        msg = _failure(module)
        assert "bucket bkt,bkt2 holds a comma" in msg
        assert "one bucket" in msg
        module.warn.assert_not_called()
        array.blade.get_buckets.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("bucket", ["bk*", "*bkt", "realm1::*"])
    def test_pattern_for_the_bucket_is_refused(self, bucket, check_mode):
        array = self._array()
        module = _run(
            array,
            check_mode=check_mode,
            bucket=bucket,
            keep_previous_for="30d",
        )
        assert _failure(module) == _pattern_failure(bucket)
        module.warn.assert_not_called()
        array.blade.get_lifecycle_rules.assert_not_called()
        assert array.writes() == 0

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("bucket", ["zz*", "realm1::zz*", "*::zz"])
    def test_pattern_without_a_match_is_refused(self, bucket, check_mode):
        """The array does not answer it with the words of a missing bucket"""
        array = self._array()
        module = _run(
            array,
            check_mode=check_mode,
            bucket=bucket,
            keep_previous_for="30d",
        )
        assert _failure(module) == (
            "Failed to read bucket {0}. Error: Bucket was not found.".format(bucket)
        )
        array.blade.get_lifecycle_rules.assert_not_called()
        assert array.writes() == 0

    def test_bucket_in_another_letter_case_is_the_same_bucket(self):
        """The array changes a rule only under the stored spelling"""
        array = self._array()
        module = _run(array, bucket="REALM1::BKT", keep_previous_for="3d")
        assert _changed(module) is False
        module = _run(array, bucket="REALM1::BKT", keep_previous_for="6d")
        assert _changed(module) is True
        assert module.params["bucket"] == "realm1::bkt"
        call = array.blade.patch_lifecycle_rules.call_args[1]
        assert call["names"] == ["realm1::bkt/rule1"]
        assert array.rules["realm1::bkt/rule1"].keep_previous_version_for == 6 * DAY
        assert array.rules["bkt/rule1"].keep_previous_version_for == 2 * DAY
        module = _run(array, bucket="REALM1::BKT", keep_previous_for="6d")
        assert _changed(module) is False

    def test_create_and_delete_use_the_stored_bucket_name(self):
        array = self._array()
        params = {"bucket": "Realm1::Bkt", "name": "rule9", "keep_current_for": "2d"}
        assert _changed(_run(array, **params)) is True
        assert _post_body(array)["bucket"] == {"name": "realm1::bkt"}
        assert "realm1::bkt/rule9" in array.rules
        assert _changed(_run(array, **params)) is False
        params["state"] = "absent"
        assert _changed(_run(array, **params)) is True
        array.blade.delete_lifecycle_rules.assert_called_once_with(
            names=["realm1::bkt/rule9"]
        )
        assert _changed(_run(array, **params)) is False

    def test_blank_before_the_bucket_name_is_the_same_bucket(self):
        """The array drops the blank and finds the bucket"""
        array = self._array()
        module = _run(array, bucket=" bkt", keep_previous_for="2d")
        assert _changed(module) is False
        module = _run(array, bucket=" bkt", keep_previous_for="6d")
        assert _changed(module) is True
        assert module.params["bucket"] == "bkt"
        call = array.blade.patch_lifecycle_rules.call_args[1]
        assert call["names"] == ["bkt/rule1"]
        assert array.rules["bkt/rule1"].keep_previous_version_for == 6 * DAY
        assert array.writes() == 1

    def test_rule_name_in_another_letter_case_is_another_rule(self):
        array = self._array()
        params = {"name": "RULE1", "keep_previous_for": "30d"}
        assert _changed(_run(array, **params)) is True
        assert array.rules["bkt/RULE1"].keep_previous_version_for == 30 * DAY
        assert array.rules["bkt/rule1"].keep_previous_version_for == 2 * DAY
        assert _changed(_run(array, **params)) is False
        assert array.writes() == 1

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_blank_bucket_is_reported(self, check_mode):
        array = self._array()
        module = _run(
            array,
            check_mode=check_mode,
            bucket="",
            keep_previous_for="30d",
        )
        assert _failure(module) == (
            "Failed to read bucket . Error: Missing or invalid parameter."
        )
        array.blade.get_lifecycle_rules.assert_not_called()
        assert array.writes() == 0

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_blank_rule_name_is_reported(self, check_mode):
        """It is not taken for a rule that is missing and has to be created"""
        array = self._array()
        module = _run(
            array,
            check_mode=check_mode,
            name="",
            keep_previous_for="30d",
        )
        assert _failure(module) == (
            "Failed to read lifecycle rule  for bucket bkt. Error: " + BAD_RULE_NAME
        )
        assert array.writes() == 0
        assert len(array.rules) == 4

    def test_failure_names_the_bucket_as_the_array_stores_it(self):
        array = self._array()
        array.refuse["patch_lifecycle_rules"] = REFUSED
        module = _run(array, bucket="BKT", keep_previous_for="6d")
        assert _failure(module) == (
            "Failed to update lifecycle rule rule1 for bucket bkt. "
            "Error: Operation not permitted."
        )


class TestAbsentNames:
    """state=absent for a name that no bucket and no rule has changes nothing.

    Such a rule is not there. That is settled from the task alone, before
    the array is contacted, and nothing is deleted: not the first rule of a
    list of names, and not the rule of a bucket a pattern matches.
    """

    @staticmethod
    def _array():
        # bkt2* matches one bucket, and bkt/rule1 is the first of every list
        return _Array(
            buckets=("bkt", "bkt2", "realm1::bkt"),
            rules={
                "bkt/rule1": {"keep_previous_version_for": 2 * DAY},
                "bkt/rule2": {"keep_previous_version_for": 5 * DAY},
                "bkt2/rule1": {"keep_previous_version_for": 4 * DAY},
                "realm1::bkt/rule1": {"keep_previous_version_for": 3 * DAY},
            },
        )

    @staticmethod
    def _unchanged(module, array, warning):
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once_with(warning)
        # decided from the task: no login, and the array is not even asked
        array.login.assert_not_called()
        assert array.blade.mock_calls == []
        assert len(array.rules) == 4

    def test_module_runs_with_the_name_helpers_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        for helper in ("absent_unless_one_object_name", "one_object_name"):
            assert getattr(sys.modules[MOD], helper) is getattr(real_common, helper)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "name,why",
        [
            ("rule1,rule2", "pattern"),
            ("rule1,bkt2/rule1", "pattern"),
            ("rule1,", "pattern"),
            (",rule1", "pattern"),
            ("rule1*,", "pattern"),
            ("rule1*,rule2", "pattern"),
            ("", "empty"),
            ("  ", "empty"),
            ("rule1\nrule2", "control"),
        ],
    )
    def test_name_of_no_rule_ends_the_removal_unchanged(self, name, why, check_mode):
        array = self._array()
        module = _run(array, check_mode=check_mode, state="absent", name=name)
        self._unchanged(module, array, _no_name("name", name, why))

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["rule1*", " rule1* "])
    def test_rule_whose_name_holds_an_asterisk_is_deleted_and_no_other(
        self, name, check_mode
    ):
        # a * in the name of a rule is a character of it, not a pattern
        array = self._array()
        array.add_rule("bkt/rule1*", keep_previous_version_for=DAY)
        params = {"state": "absent", "name": name}
        module = _run(array, check_mode=check_mode, **params)
        assert _changed(module) is True
        module.warn.assert_not_called()
        array.blade.get_lifecycle_rules.assert_called_once_with(names=["bkt/rule1*"])
        if check_mode:
            assert array.writes() == 0
            assert len(array.rules) == 5
            return
        array.blade.delete_lifecycle_rules.assert_called_once_with(names=["bkt/rule1*"])
        assert sorted(array.rules) == [
            "bkt/rule1",
            "bkt/rule2",
            "bkt2/rule1",
            "realm1::bkt/rule1",
        ]
        again = _run(array, **params)
        assert _unchanged_message(again) is None
        again.warn.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["rule1*", "rule*", "*", "RULE1*"])
    def test_asterisk_in_a_rule_name_matches_no_other_rule(self, name, check_mode):
        array = self._array()
        module = _run(array, check_mode=check_mode, state="absent", name=name)
        assert _unchanged_message(module) is None
        module.warn.assert_not_called()
        array.blade.get_lifecycle_rules.assert_called_once_with(names=["bkt/" + name])
        assert array.writes() == 0
        assert len(array.rules) == 4

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "bucket,why",
        [
            ("bkt,bkt2", "pattern"),
            ("bkt,", "pattern"),
            (",bkt", "pattern"),
            ("bkt2*", "pattern"),
            ("bk*", "pattern"),
            ("realm1::*", "pattern"),
            ("*", "pattern"),
            ("zz*", "pattern"),
            ("", "empty"),
            ("  ", "empty"),
            ("bkt\nbkt2", "control"),
        ],
    )
    def test_name_of_no_bucket_ends_the_removal_unchanged(
        self, bucket, why, check_mode
    ):
        array = self._array()
        module = _run(array, check_mode=check_mode, state="absent", bucket=bucket)
        self._unchanged(module, array, _no_name("bucket", bucket, why))

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "bucket,option,value",
        [
            ("realm1::", "bucket", ""),
            ("realm1:: ", "bucket", " "),
            ("::bkt", "realm of bucket", ""),
            (" ::bkt", "realm of bucket", " "),
            ("realm1::::bkt", "realm of bucket", ""),
        ],
    )
    def test_bucket_name_with_an_empty_part_ends_the_removal_unchanged(
        self, bucket, option, value, check_mode
    ):
        array = self._array()
        module = _run(array, check_mode=check_mode, state="absent", bucket=bucket)
        self._unchanged(module, array, _no_name(option, value, "empty"))

    def test_bucket_is_judged_before_the_rule(self):
        array = self._array()
        module = _run(array, state="absent", bucket="bk*", name="rule1,rule2")
        self._unchanged(module, array, _no_name("bucket", "bk*"))

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "params",
        [
            {"name": "rule1,rule2"},
            {"bucket": "bkt,bkt2"},
            {"bucket": "bkt2*"},
            {"bucket": ""},
            {"name": ""},
        ],
    )
    def test_only_a_removing_task_is_settled_by_its_names(self, params, check_mode):
        array = self._array()
        module = _run(array, check_mode=check_mode, keep_previous_for="30d", **params)
        # state=present is refused as it always was, each name in its own way
        _failure(module)
        module.warn.assert_not_called()
        assert array.writes() == 0
        assert len(array.rules) == 4

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", [" rule1", "rule1 ", " rule1 "])
    @pytest.mark.parametrize(
        "bucket,stored",
        [("bkt", "bkt"), (" BKT ", "bkt"), ("Realm1::Bkt", "realm1::bkt")],
    )
    def test_blanks_around_the_rule_name_are_not_part_of_it(
        self, bucket, stored, name, check_mode
    ):
        array = self._array()
        params = {"state": "absent", "bucket": bucket, "name": name}
        module = _run(array, check_mode=check_mode, **params)
        assert _changed(module) is True
        module.warn.assert_not_called()
        array.blade.get_lifecycle_rules.assert_called_once_with(
            names=[stored + "/rule1"]
        )
        if check_mode:
            assert array.writes() == 0
            return
        # deleted under the name the array returned for the rule
        array.blade.delete_lifecycle_rules.assert_called_once_with(
            names=[stored + "/rule1"]
        )
        assert stored + "/rule1" not in array.rules
        assert len(array.rules) == 3
        assert _changed(_run(array, **params)) is False

    def test_rule_is_deleted_under_the_name_the_array_returned(self):
        # whatever name the array returns for the rule it was asked for, that
        # name is the one the delete request carries
        array = self._array()
        array.blade.get_lifecycle_rules = Mock(
            return_value=_response(
                items=[SimpleNamespace(name="realm1::bkt/rule1", rule_id="rule1")]
            )
        )
        module = _run(array, state="absent", bucket="BKT", name="rule1")
        assert _changed(module) is True
        array.blade.get_lifecycle_rules.assert_called_once_with(names=["bkt/rule1"])
        array.blade.delete_lifecycle_rules.assert_called_once_with(
            names=["realm1::bkt/rule1"]
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["RULE1", "Rule1", "rule9"])
    def test_rule_of_another_spelling_is_another_rule(self, name, check_mode):
        array = self._array()
        module = _run(array, check_mode=check_mode, state="absent", name=name)
        assert _unchanged_message(module) is None
        module.warn.assert_not_called()
        assert array.writes() == 0
        assert len(array.rules) == 4


class TestContextNotInFleet:
    """A context that names no array of the fleet fails every task as that"""

    @staticmethod
    def _message(context):
        return (
            "Array {0} named in context is not in the fleet. Error: Cannot find "
            "array in fleet".format(context)
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "params",
        [
            {"state": "absent"},
            {"state": "absent", "bucket": "nope"},
            {"state": "absent", "name": "rule9"},
            {"keep_previous_for": "30d"},
            {"bucket": "nope", "keep_previous_for": "30d"},
        ],
    )
    def test_bucket_read_refused_for_the_context(self, params, check_mode):
        array = _Array(rules={"bkt/rule1": {"keep_previous_version_for": 2 * DAY}})
        array.refuse["get_buckets"] = NOT_IN_FLEET
        module = _run(array, check_mode=check_mode, context="Array9", **params)
        assert _failure(module) == self._message("Array9")
        module.exit_json.assert_not_called()
        array.blade.get_buckets.assert_called_once_with(
            names=[params.get("bucket", "bkt")], context_names=["Array9"]
        )
        array.blade.get_lifecycle_rules.assert_not_called()
        assert array.writes() == 0
        assert len(array.rules) == 1

    @pytest.mark.parametrize("state", ["present", "absent"])
    def test_any_other_refusal_keeps_its_message(self, state):
        array = _Array()
        array.refuse["get_buckets"] = REFUSED
        module = _run(array, state=state, context="array9", keep_previous_for="30d")
        assert _failure(module) == (
            "Failed to read bucket bkt. Error: Operation not permitted."
        )

    @pytest.mark.parametrize("state", ["present", "absent"])
    def test_task_without_a_context_keeps_the_message_of_the_array(self, state):
        array = _Array()
        array.refuse["get_buckets"] = NOT_IN_FLEET
        module = _run(array, state=state, keep_previous_for="30d")
        assert _failure(module) == (
            "Failed to read bucket bkt. Error: Cannot find array in fleet"
        )


class TestBucket:
    """The bucket has to exist, and to be live for a new or changed rule"""

    @pytest.mark.parametrize("bucket", ["nope", "realm1::bkt", "zznorealm::bkt"])
    @pytest.mark.parametrize("check_mode", [True, False])
    def test_missing_bucket(self, check_mode, bucket):
        """A rule cannot be created or changed without its bucket"""
        array = _Array(buckets=("bkt",))
        module = _run(
            array, check_mode=check_mode, bucket=bucket, keep_previous_for="2d"
        )
        assert _failure(module) == "Specified bucket {0} does not exist".format(bucket)
        assert array.writes() == 0

    def test_bare_name_is_not_the_bucket_of_a_realm(self):
        """Only the realm bucket exists; the bare name is not resolved to it"""
        array = _Array(buckets=("realm1::bkt",))
        module = _run(array, bucket="bkt", keep_previous_for="2d")
        assert _failure(module) == "Specified bucket bkt does not exist"
        assert not array.rules

    @pytest.mark.parametrize("state", ["present", "absent"])
    def test_refused_read_of_the_bucket_is_not_a_missing_bucket(self, state):
        array = _Array()
        array.refuse["get_buckets"] = REFUSED
        module = _run(array, state=state, keep_previous_for="2d")
        assert _failure(module) == (
            "Failed to read bucket bkt. Error: Operation not permitted."
        )
        assert array.writes() == 0

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_refused_read_of_the_rule_is_not_a_missing_rule(self, check_mode):
        array = _Array(
            buckets=("realm1::bkt",),
            rules={"realm1::bkt/rule1": {"keep_previous_version_for": 2 * DAY}},
        )
        array.refuse["get_lifecycle_rules"] = REFUSED
        module = _run(
            array, check_mode=check_mode, bucket="realm1::bkt", keep_previous_for="3d"
        )
        assert _failure(module) == (
            "Failed to read lifecycle rule rule1 for bucket realm1::bkt. "
            "Error: Operation not permitted."
        )
        assert array.writes() == 0

    def test_refused_read_of_the_rule_with_state_absent(self):
        array = _Array(rules={"bkt/rule1": {"keep_previous_version_for": 2 * DAY}})
        array.refuse["get_lifecycle_rules"] = REFUSED
        module = _run(array, state="absent")
        assert "Failed to read lifecycle rule rule1 for bucket bkt" in _failure(module)

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_rule_for_a_destroyed_bucket_is_refused(self, check_mode):
        array = _Array(buckets=("bkt", "bkt2"), destroyed=("bkt2",))
        module = _run(
            array, check_mode=check_mode, bucket="bkt2", keep_previous_for="2d"
        )
        msg = _failure(module)
        assert msg.startswith("Specified bucket bkt2 is destroyed.")
        array.blade.get_lifecycle_rules.assert_not_called()
        assert array.writes() == 0

    def test_absent_on_a_destroyed_bucket_changes_nothing(self):
        array = _Array(
            buckets=("bkt", "bkt2"),
            destroyed=("bkt2",),
            rules={"bkt2/rule1": {"keep_previous_version_for": 2 * DAY}},
        )
        module = _run(array, bucket="bkt2", state="absent")
        assert _unchanged_message(module) is None
        assert array.writes() == 0

    def test_live_bucket_of_a_realm_with_a_destroyed_namesake(self):
        array = _Array(buckets=("bkt", "realm1::bkt"), destroyed=("bkt",))
        module = _run(array, bucket="realm1::bkt", keep_previous_for="2d")
        assert _changed(module) is True
        assert sorted(array.rules) == ["realm1::bkt/rule1"]


class TestAbsentWithoutBucket:
    """state=absent changes nothing when the array says the bucket does not exist"""

    @staticmethod
    def _array():
        return _Array(
            buckets=("bkt", "realm1::bkt", "realm1::only"),
            rules={
                "bkt/rule1": {"keep_previous_version_for": 9 * DAY},
                "realm1::bkt/rule1": {"keep_previous_version_for": 2 * DAY},
                "realm1::only/rule1": {"keep_previous_version_for": 4 * DAY},
            },
        )

    @staticmethod
    def _message(bucket, name="rule1"):
        return (
            "The array reports that bucket {0} does not exist, so lifecycle rule "
            "{1} is taken as absent.".format(bucket, name)
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "bucket",
        ["nope", "NOPE", "realm1::nope", "zznorealm::bkt", "realm2::bkt", "only"],
    )
    def test_missing_bucket_is_no_change(self, bucket, check_mode):
        """At array level, in a realm, in a realm that does not exist, and a
        bare name that only a realm has
        """
        array = self._array()
        module = _run(array, check_mode=check_mode, state="absent", bucket=bucket)
        assert _unchanged_message(module) == self._message(bucket)
        array.blade.get_buckets.assert_called_once_with(names=[bucket])
        array.blade.get_lifecycle_rules.assert_not_called()
        assert array.writes() == 0
        assert len(array.rules) == 3

    @staticmethod
    def _array_of_a_realm_administrator():
        """Three buckets with a rule each; the identity is shown one of them"""
        return _Array(
            buckets=("bkt", "realm1::bkt", "realm2::bkt"),
            rules={
                "bkt/rule1": {"keep_previous_version_for": 9 * DAY},
                "realm1::bkt/rule1": {"keep_previous_version_for": 2 * DAY},
                "realm2::bkt/rule1": {"keep_previous_version_for": 4 * DAY},
            },
            realm="realm1",
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("bucket", ["bkt", "BKT"])
    def test_bucket_outside_the_realm_of_the_administrator(self, bucket, check_mode):
        """The array answers "does not exist" for a bucket it does not show
        the identity. A name without a realm has no realm to read, so the
        message passes that answer on and claims no more
        """
        array = self._array_of_a_realm_administrator()
        module = _run(array, check_mode=check_mode, state="absent", bucket=bucket)
        message = _unchanged_message(module)
        assert message == self._message(bucket)
        assert message.startswith("The array reports that bucket ")
        assert "has no" not in message
        array.blade.get_realms.assert_not_called()
        array.blade.get_lifecycle_rules.assert_not_called()
        assert array.writes() == 0
        assert len(array.rules) == 3

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_bucket_outside_the_realm_fails_with_present(self, check_mode):
        array = self._array_of_a_realm_administrator()
        module = _run(
            array, check_mode=check_mode, bucket="realm2::bkt", keep_current_for="7d"
        )
        assert _failure(module) == "Specified bucket realm2::bkt does not exist"
        array.blade.get_realms.assert_not_called()
        assert array.writes() == 0
        assert len(array.rules) == 3

    def test_bucket_of_the_realm_of_the_administrator(self):
        """Its own bucket is found, the rule goes and no message is given"""
        array = self._array_of_a_realm_administrator()
        module = _run(array, state="absent", bucket="REALM1::BKT")
        assert _changed(module) is True
        assert "msg" not in module.exit_json.call_args[1]
        assert sorted(array.rules) == ["bkt/rule1", "realm2::bkt/rule1"]

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_pattern_of_a_realm_administrator_removes_nothing(self, check_mode):
        """The pattern matches the one bucket the identity is shown"""
        array = self._array_of_a_realm_administrator()
        module = _run(array, check_mode=check_mode, state="absent", bucket="*::bkt")
        assert _unchanged_message(module) is None
        module.warn.assert_called_once_with(_no_name("bucket", "*::bkt"))
        array.login.assert_not_called()
        assert len(array.rules) == 3

    def test_pattern_of_a_realm_administrator_still_fails_with_present(self):
        array = self._array_of_a_realm_administrator()
        module = _run(array, check_mode=True, bucket="*::bkt", keep_current_for="7d")
        assert _failure(module) == _pattern_failure("*::bkt")
        assert len(array.rules) == 3

    def test_message_names_the_rule(self):
        array = self._array()
        module = _run(array, state="absent", bucket="realm1::nope", name="rule9")
        assert _unchanged_message(module) == self._message("realm1::nope", "rule9")

    def test_other_options_do_not_matter(self):
        array = self._array()
        module = _run(
            array,
            state="absent",
            bucket="nope",
            keep_previous_for="2d",
            keep_current_until="2031-01-01",
            prefix="logs/",
            enabled=False,
        )
        assert _unchanged_message(module) == self._message("nope")
        module.warn.assert_not_called()

    def test_teardown_run_twice(self):
        """The rule is deleted, the bucket goes, and the same task runs again"""
        array = self._array()
        params = {"bucket": "realm1::bkt", "state": "absent"}
        module = _run(array, **params)
        assert _changed(module) is True
        assert "msg" not in module.exit_json.call_args[1]
        del array.buckets["realm1::bkt"]
        for check_mode in (True, False):
            module = _run(array, check_mode=check_mode, **params)
            assert _unchanged_message(module) == self._message("realm1::bkt")
        assert array.writes() == 1
        assert sorted(array.rules) == ["bkt/rule1", "realm1::only/rule1"]

    def test_context_is_passed(self):
        array = self._array()
        module = _run(array, state="absent", bucket="nope", context="array2")
        assert _unchanged_message(module) == self._message("nope")
        array.blade.get_buckets.assert_called_once_with(
            names=["nope"], context_names=["array2"]
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_present_still_fails(self, check_mode):
        array = self._array()
        module = _run(
            array, check_mode=check_mode, bucket="realm1::nope", keep_current_for="7d"
        )
        assert _failure(module) == "Specified bucket realm1::nope does not exist"
        assert array.writes() == 0

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("error", [REFUSED, NO_MATCH, NO_NAME, "Internal error."])
    def test_any_other_answer_still_fails(self, error, check_mode):
        """Only the words of a missing bucket make the task end unchanged"""
        array = self._array()
        array.refuse["get_buckets"] = error
        module = _run(array, check_mode=check_mode, state="absent", bucket="nope")
        assert _failure(module) == "Failed to read bucket nope. Error: " + error
        array.blade.get_lifecycle_rules.assert_not_called()
        assert array.writes() == 0

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("bucket", ["realm1::*", "realm1::o*", "bk*", "*"])
    def test_pattern_that_matches_buckets_removes_nothing(self, bucket, check_mode):
        """Two buckets, one bucket and every bucket"""
        array = self._array()
        module = _run(array, check_mode=check_mode, state="absent", bucket=bucket)
        assert _unchanged_message(module) is None
        module.warn.assert_called_once_with(_no_name("bucket", bucket))
        array.login.assert_not_called()
        assert array.blade.mock_calls == []
        assert len(array.rules) == 3

    def test_missing_rule_of_a_bucket_gives_no_message(self):
        array = self._array()
        module = _run(array, state="absent", bucket="realm1::bkt", name="rule9")
        assert _unchanged_message(module) is None
        assert array.writes() == 0

    def test_namesakes_of_a_missing_bucket_keep_their_rules(self):
        array = self._array()
        module = _run(array, state="absent", bucket="realm2::bkt")
        assert _unchanged_message(module) == self._message("realm2::bkt")
        assert sorted(array.rules) == [
            "bkt/rule1",
            "realm1::bkt/rule1",
            "realm1::only/rule1",
        ]
        array.blade.delete_lifecycle_rules.assert_not_called()


class TestAbsentRealmOfTheBucket:
    """state=absent without the bucket, the bucket named in a realm: the realm
    is read, and a realm the identity of the task is not shown fails the task
    """

    @staticmethod
    def _array(realm=None):
        """A bucket with a rule at array level and in two realms, a realm
        without a bucket and a destroyed realm. realm is the realm of a
        realm-scoped administrator, None is the array administrator
        """
        return _Array(
            buckets=("bkt", "realm1::bkt", "realm2::bkt"),
            rules={
                "bkt/rule1": {"keep_previous_version_for": 9 * DAY},
                "realm1::bkt/rule1": {"keep_previous_version_for": 2 * DAY},
                "realm2::bkt/rule1": {"keep_previous_version_for": 4 * DAY},
            },
            realms=("realm3",),
            destroyed_realms=("realm4",),
            realm=realm,
        )

    @staticmethod
    def _message(bucket, name="rule1"):
        return (
            "The array reports that bucket {0} does not exist, so lifecycle rule "
            "{1} is taken as absent.".format(bucket, name)
        )

    @staticmethod
    def _not_shown(bucket, realm):
        return (
            "Bucket {0} cannot be looked up: realm {1} is not shown to the "
            "identity of this task.".format(bucket, realm)
        )

    @staticmethod
    def _untouched(array):
        array.blade.get_lifecycle_rules.assert_not_called()
        assert array.writes() == 0
        assert sorted(array.rules) == [
            "bkt/rule1",
            "realm1::bkt/rule1",
            "realm2::bkt/rule1",
        ]

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "bucket,realm",
        [
            ("realm2::bkt", "realm2"),
            ("REALM2::BKT", "REALM2"),
            ("realm2::nope", "realm2"),
            (" realm2::bkt", "realm2"),
            ("realm2::a::bkt", "realm2"),
            ("realm3::bkt", "realm3"),
            ("realm4::bkt", "realm4"),
        ],
    )
    def test_realm_that_is_not_shown_fails(self, bucket, realm, check_mode):
        """A bucket that exists and a name without a bucket, in a realm, in a
        realm without a bucket and in a destroyed realm, are all answered the
        same: the realm is read as nothing, so the rule is not taken as absent
        """
        array = self._array(realm="realm1")
        module = _run(array, check_mode=check_mode, state="absent", bucket=bucket)
        assert _failure(module) == self._not_shown(bucket, realm)
        module.exit_json.assert_not_called()
        array.blade.get_buckets.assert_called_once_with(names=[bucket])
        array.blade.get_realms.assert_called_once_with(names=[realm])
        self._untouched(array)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("realm", [None, "realm1"])
    @pytest.mark.parametrize(
        "bucket,read", [("zznorealm::bkt", "zznorealm"), ("ZZNOREALM::x", "ZZNOREALM")]
    )
    def test_realm_that_does_not_exist_is_no_change(
        self, bucket, read, realm, check_mode
    ):
        """A realm that does not exist has no bucket, for every identity"""
        array = self._array(realm=realm)
        module = _run(array, check_mode=check_mode, state="absent", bucket=bucket)
        assert _unchanged_message(module) == self._message(bucket)
        array.blade.get_realms.assert_called_once_with(names=[read])
        self._untouched(array)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "realm,bucket,read",
        [
            (None, "realm1::nope", "realm1"),
            (None, "REALM2::NOPE", "REALM2"),
            (None, " realm1::nope", "realm1"),
            (None, "realm3::bkt", "realm3"),
            (None, "realm4::bkt", "realm4"),
            ("realm1", "realm1::nope", "realm1"),
            ("realm1", "REALM1::NOPE", "REALM1"),
            ("realm2", "realm2::nope", "realm2"),
        ],
    )
    def test_missing_bucket_of_a_realm_that_is_shown_is_no_change(
        self, realm, bucket, read, check_mode
    ):
        """The array administrator is shown every realm, a destroyed one too;
        a realm-scoped administrator is shown its own
        """
        array = self._array(realm=realm)
        module = _run(array, check_mode=check_mode, state="absent", bucket=bucket)
        assert _unchanged_message(module) == self._message(bucket)
        array.blade.get_realms.assert_called_once_with(names=[read])
        self._untouched(array)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "realm,bucket",
        [
            (None, "nope"),
            ("realm1", "nope"),
            ("realm1", "bkt"),
            ("realm1", "BKT"),
        ],
    )
    def test_name_without_a_realm_reads_no_realm(self, realm, bucket, check_mode):
        """Nothing tells a bucket that is not shown from one that does not
        exist when the name holds no realm: the result and the message stay
        """
        array = self._array(realm=realm)
        module = _run(array, check_mode=check_mode, state="absent", bucket=bucket)
        assert _unchanged_message(module) == self._message(bucket)
        array.blade.get_realms.assert_not_called()
        self._untouched(array)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("realm", [None, "realm1"])
    @pytest.mark.parametrize(
        "params",
        [
            {"state": "absent"},
            {"state": "absent", "name": "rule9"},
            {"state": "absent", "bucket": "REALM1::BKT"},
            {"keep_previous_for": "2d"},
            {"keep_previous_for": "3d"},
            {"name": "rule9", "keep_current_for": "7d"},
        ],
    )
    def test_bucket_that_is_found_reads_no_realm(self, params, realm, check_mode):
        """Delete, missing rule, same values, update and create"""
        array = self._array(realm=realm)
        params = dict({"bucket": "realm1::bkt"}, **params)
        module = _run(array, check_mode=check_mode, **params)
        assert not module.fail_json.called, module.fail_json.call_args
        assert "msg" not in module.exit_json.call_args[1]
        array.blade.get_realms.assert_not_called()

    def test_destroyed_bucket_reads_no_realm(self):
        array = _Array(buckets=("realm1::bkt",), destroyed=("realm1::bkt",))
        module = _run(array, state="absent", bucket="realm1::bkt")
        assert _unchanged_message(module) is None
        array.blade.get_realms.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("realm", [None, "realm1"])
    @pytest.mark.parametrize("bucket", ["realm2::nope", "zznorealm::bkt"])
    def test_present_reads_no_realm(self, bucket, realm, check_mode):
        """state=present without the bucket fails as before"""
        array = self._array(realm=realm)
        module = _run(
            array, check_mode=check_mode, bucket=bucket, keep_current_for="7d"
        )
        assert _failure(module) == "Specified bucket {0} does not exist".format(bucket)
        array.blade.get_realms.assert_not_called()
        self._untouched(array)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("error", [REFUSED, NO_REALM_MATCH, "Internal error."])
    def test_any_other_answer_for_the_realm_fails(self, error, check_mode):
        """Only the words of a missing realm say that there is no realm"""
        array = self._array()
        array.refuse["get_realms"] = error
        module = _run(
            array, check_mode=check_mode, state="absent", bucket="realm1::nope"
        )
        assert _failure(module) == "Failed to read realm realm1. Error: " + error
        module.exit_json.assert_not_called()
        self._untouched(array)

    def test_rule_of_a_realm_that_is_not_shown_is_left_for_the_administrator(self):
        """The task fails for the realm-scoped administrator and the rule
        stays; the array administrator then deletes it, and the rerun without
        the bucket and without the realm is no change
        """
        array = self._array(realm="realm1")
        params = {"bucket": "realm2::bkt", "state": "absent"}
        for check_mode in (True, False):
            module = _run(array, check_mode=check_mode, **params)
            assert _failure(module) == self._not_shown("realm2::bkt", "realm2")
        self._untouched(array)
        array.realm = None
        module = _run(array, **params)
        assert _changed(module) is True
        assert "msg" not in module.exit_json.call_args[1]
        assert sorted(array.rules) == ["bkt/rule1", "realm1::bkt/rule1"]
        del array.buckets["realm2::bkt"]
        module = _run(array, **params)
        assert _unchanged_message(module) == self._message("realm2::bkt")
        del array.realms["realm2"]
        module = _run(array, **params)
        assert _unchanged_message(module) == self._message("realm2::bkt")
        assert array.writes() == 1

    def test_realm_read_needs_realms(self):
        """An array without realms has no realm to read"""
        array = self._array(realm="realm1")
        module = _run(array, api_version="2.18", state="absent", bucket="realm2::bkt")
        assert _unchanged_message(module) == self._message("realm2::bkt")
        array.blade.get_realms.assert_not_called()

    def test_realm_read_at_the_first_version_with_realms(self):
        array = self._array(realm="realm1")
        module = _run(array, api_version="2.19", state="absent", bucket="realm2::bkt")
        assert _failure(module) == self._not_shown("realm2::bkt", "realm2")
        array.blade.get_realms.assert_called_once_with(names=["realm2"])

    @pytest.mark.parametrize("api_version", ["2.24", "2.30"])
    def test_context_is_passed_to_the_realm_read(self, api_version):
        array = self._array(realm="realm1")
        module = _run(
            array,
            api_version=api_version,
            state="absent",
            bucket="realm2::bkt",
            context="array2",
        )
        assert _failure(module) == self._not_shown("realm2::bkt", "realm2")
        array.blade.get_realms.assert_called_once_with(
            names=["realm2"], context_names=["array2"]
        )

    def test_context_before_the_realm_read_takes_one(self):
        """The realm of another fleet member cannot be read, so nothing is
        read and the answer of the array is passed on
        """
        array = self._array(realm="realm1")
        module = _run(
            array,
            api_version="2.23",
            state="absent",
            bucket="realm2::bkt",
            context="array2",
        )
        assert _unchanged_message(module) == self._message("realm2::bkt")
        array.blade.get_buckets.assert_called_once_with(
            names=["realm2::bkt"], context_names=["array2"]
        )
        array.blade.get_realms.assert_not_called()

    def test_fleet_member_reads_the_realm_with_its_own_name_as_context(self):
        array = self._array()
        array.fleet = True
        module = _run(array, state="absent", bucket="zznorealm::bkt")
        assert _unchanged_message(module) == self._message("zznorealm::bkt")
        array.blade.get_realms.assert_called_once_with(
            names=["zznorealm"], context_names=["array1"]
        )


class TestOptions:
    """Option checks made before anything is read or written"""

    @pytest.mark.parametrize(
        "option", ["keep_previous_for", "keep_current_for", "abort_uploads_after"]
    )
    def test_duration_unit(self, option):
        array = _Array()
        module = _run(array, **{option: "3h"})
        assert _failure(module) == (
            "'{0}' format incorrect - specify as 'd' or 'w'".format(option)
        )
        array.blade.get_buckets.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("rule", [True, False])
    @pytest.mark.parametrize(
        "option", ["keep_previous_for", "keep_current_for", "abort_uploads_after"]
    )
    @pytest.mark.parametrize("value", ["d", "w", "D", "xd", "-2d", "1.5d", "2dd"])
    def test_duration_without_a_whole_number(self, value, option, rule, check_mode):
        """Refused the same way for a new rule and an existing one"""
        rules = {"bkt/rule1": {"keep_previous_version_for": 2 * DAY}} if rule else {}
        array = _Array(rules=rules)
        module = _run(array, check_mode=check_mode, **{option: value})
        assert _failure(module) == (
            "'{0}' format incorrect - specify a whole number of days or weeks, "
            "for example 30d or 2w".format(option)
        )
        array.blade.get_buckets.assert_not_called()
        assert array.writes() == 0

    @pytest.mark.parametrize("value", ["d", "3h"])
    def test_duration_is_checked_before_the_array_is_contacted(self, value):
        module = _module(keep_current_for=value)
        get_system = Mock()
        with _helpers(), patch(MOD + ".AnsibleModule", return_value=module), patch(
            MOD + ".get_system", get_system
        ):
            with pytest.raises(SystemExit):
                main()
        assert "'keep_current_for' format incorrect" in _failure(module)
        get_system.assert_not_called()

    @pytest.mark.parametrize("value, expected", [("2D", 2 * DAY), ("1W", 7 * DAY)])
    def test_unit_in_upper_case(self, value, expected):
        array = _Array()
        assert _changed(_run(array, keep_current_for=value)) is True
        assert _post_body(array)["keep_current_version_for"] == expected

    def test_date_format(self):
        array = _Array()
        module = _run(array, keep_current_until="01/01/2031")
        assert _failure(module) == "Incorrect data format, should be YYYY-MM-DD"
        assert array.writes() == 0

    def test_date_in_the_past_warns(self):
        array = _Array()
        module = _run(array, keep_current_until="2020-01-01")
        assert _changed(module) is True
        module.warn.assert_called_once()

    def test_sdk_is_required(self):
        array = _Array()
        module = _module(keep_previous_for="2d")
        with _helpers(), patch(MOD + ".HAS_PYPURECLIENT", False), patch(
            MOD + ".AnsibleModule", return_value=module
        ), patch(MOD + ".get_system", return_value=array.blade):
            with pytest.raises(SystemExit):
                main()
        assert "py-pure-client sdk is required" in _failure(module)


class TestContextOnEveryRequest:
    """With a context every request of a task carries it, a read as a write.

    A request without it goes to the array that receives the request, so a
    rule read on the fleet member the task names is changed or deleted
    there and nowhere else. Without a context no request carries one.
    """

    # (the task, the number of requests that change the array)
    TASKS = [
        ({"name": "rule9", "keep_current_for": "7d"}, 1),
        ({"name": "rule9", "keep_current_for": "7d", "enabled": False}, 2),
        ({"name": "rule9", "keep_current_until": "2031-01-01"}, 1),
        ({"keep_previous_for": "6d", "prefix": "logs/"}, 1),
        ({"keep_current_until": "2031-01-01"}, 1),
        ({"state": "absent"}, 1),
        ({"state": "absent", "bucket": "realm2::bkt"}, 0),
    ]

    @staticmethod
    def _run(task, context, fleet=False):
        array = _Array(
            rules={"bkt/rule1": {"keep_previous_version_for": 2 * DAY}}, fleet=fleet
        )
        module = _run(array, context=context, **task)
        assert not module.fail_json.called, module.fail_json.call_args
        return array

    @staticmethod
    def _contexts(array):
        """The context of every request the module sent, reads and writes"""
        blade = array.blade
        sent = []
        for method in (
            blade.get_buckets,
            blade.get_realms,
            blade.get_lifecycle_rules,
            blade.post_lifecycle_rules,
            blade.patch_lifecycle_rules,
            blade.delete_lifecycle_rules,
        ):
            sent.extend(call[1].get("context_names") for call in method.call_args_list)
        return sent

    @pytest.mark.parametrize("task,writes", TASKS)
    def test_every_request_carries_the_context_of_the_task(self, task, writes):
        array = self._run(task, "array2")
        assert array.writes() == writes
        sent = self._contexts(array)
        # the reads of the bucket and of the rule, or of the realm, and the writes
        assert len(sent) == writes + 2
        assert sent == [["array2"]] * len(sent)

    @pytest.mark.parametrize("task,writes", TASKS)
    def test_fleet_member_sends_its_own_name_with_every_request(self, task, writes):
        array = self._run(task, "", fleet=True)
        assert array.writes() == writes
        sent = self._contexts(array)
        assert sent == [["array1"]] * (writes + 2)

    @pytest.mark.parametrize("task,writes", TASKS)
    def test_no_request_carries_a_context_without_one(self, task, writes):
        array = self._run(task, "")
        assert array.writes() == writes
        sent = self._contexts(array)
        assert sent == [None] * (writes + 2)


class TestContextOnAnArrayWithoutFleets:
    """Below REST 2.17 an array has no fleets and no request carries a context.

    Every request of the task is carried out on the array that receives it.
    A context that names that array asks for just that. A context that names
    another array fails the task, whatever its state and in check mode,
    before the bucket is read and before anything is written.
    """

    TASKS = TestContextOnEveryRequest.TASKS
    NO_FLEET = (
        "Array {0} named in context is not in the fleet. Error: Purity//FB on "
        "array array1 (REST API version {1}) has no fleets, which start with "
        "REST API version 2.17."
    )

    @staticmethod
    def _run(task, context, api_version="2.16", check_mode=False):
        array = _Array(rules={"bkt/rule1": {"keep_previous_version_for": 2 * DAY}})
        module = _run(
            array,
            check_mode=check_mode,
            api_version=api_version,
            context=context,
            **task
        )
        return module, array

    def test_module_runs_with_the_check_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        assert (
            lifecycle.fail_if_context_without_fleet
            is real_common.fail_if_context_without_fleet
        )

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("api_version", ["2.15", "2.16"])
    @pytest.mark.parametrize("context", ["array2", "array1,array2", "fleet1"])
    @pytest.mark.parametrize("task,writes", TASKS)
    def test_context_that_names_another_array_fails_before_any_request(
        self, task, writes, context, api_version, check_mode
    ):
        module, array = self._run(task, context, api_version, check_mode)
        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg=self.NO_FLEET.format(context, api_version)
        )
        assert array.writes() == 0
        # the bucket was not read: only the name of the array
        assert array.blade.mock_calls == [call.get_arrays()]

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("context", ["array1", "ARRAY1", " array1 "])
    @pytest.mark.parametrize("task,writes", TASKS)
    def test_context_that_names_the_array_itself_is_carried_out_on_it(
        self, task, writes, context, check_mode
    ):
        """What the same task sends without a context, after one read of
        the name of the array."""
        module, array = self._run(task, context, check_mode=check_mode)
        plain, twin = self._run(task, "", check_mode=check_mode)
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args == plain.exit_json.call_args
        assert module.warn.call_args_list == plain.warn.call_args_list
        assert array.blade.mock_calls == [call.get_arrays()] + twin.blade.mock_calls
        assert array.writes() == (0 if check_mode else writes)
        assert twin.blade.get_arrays.call_count == 0
        assert set(TestContextOnEveryRequest._contexts(array)) == {None}

    @pytest.mark.parametrize("api_version", ["2.15", "2.16", "2.17", "2.30"])
    @pytest.mark.parametrize("task,writes", TASKS)
    def test_task_without_a_context_does_not_read_the_name_of_the_array(
        self, task, writes, api_version
    ):
        module, array = self._run(task, "", api_version)
        module.fail_json.assert_not_called()
        assert array.blade.get_arrays.call_count == 0
        assert array.writes() == writes
        assert set(TestContextOnEveryRequest._contexts(array)) == {None}

    @pytest.mark.parametrize("api_version", ["2.17", "2.24", "2.30"])
    @pytest.mark.parametrize("task,writes", TASKS)
    def test_array_with_fleets_is_left_to_answer_for_the_context(
        self, task, writes, api_version
    ):
        """Unchanged: from REST 2.17 every request carries the context and
        the name of the array is not read for it."""
        module, array = self._run(task, "array2", api_version)
        module.fail_json.assert_not_called()
        assert array.blade.get_arrays.call_count == 0
        assert array.writes() == writes
        sent = TestContextOnEveryRequest._contexts(array)
        assert sent == [["array2"]] * len(sent)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("state", ["present", "absent"])
    @pytest.mark.parametrize(
        "answer, detail",
        [
            (_response(403, error=REFUSED), REFUSED),
            (_response(), "The array returned no name."),
        ],
        ids=["refused", "empty"],
    )
    def test_name_of_the_array_that_cannot_be_read_fails_the_task(
        self, answer, detail, state, check_mode
    ):
        array = _Array(rules={"bkt/rule1": {"keep_previous_version_for": 2 * DAY}})
        array.blade.get_arrays = Mock(return_value=answer)
        module = _run(
            array,
            check_mode=check_mode,
            api_version="2.16",
            state=state,
            keep_current_for="7d",
            context="array2",
        )
        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg="Failed to read the name of the array, which context array2 is "
            "compared with. Error: " + detail
        )
        assert array.writes() == 0
        assert array.blade.mock_calls == [call.get_arrays()]

    @pytest.mark.parametrize("state", ["present", "absent"])
    def test_name_that_is_no_rule_is_settled_before_the_context(self, state):
        """Unchanged: what the names of the task alone decide comes before
        the array is contacted."""
        array = _Array()
        _run(
            array,
            api_version="2.16",
            state=state,
            name="rule1,rule2",
            keep_current_for="7d",
            context="array2",
        )
        array.login.assert_not_called()
        assert array.blade.mock_calls == []
