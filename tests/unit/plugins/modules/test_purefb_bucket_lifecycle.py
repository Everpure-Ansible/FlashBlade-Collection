# Copyright: (c) 2026, Everpure Ansible Team <pure-ansible-team@everpuredata.com>
# GNU General Public License v3.0+ (see COPYING.GPLv3 or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Unit tests for purefb_bucket_lifecycle module."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import sys
import multiprocessing
import ctypes
from fnmatch import fnmatchcase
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
sys.modules[
    "ansible_collections.everpure.flashblade.plugins.module_utils.time_utils"
] = MagicMock()

from plugins.module_utils.common import (
    context_not_in_fleet as real_context_not_in_fleet,
    get_error_message as real_get_error_message,
)
from plugins.module_utils.time_utils import (
    TimeConversionError as RealTimeConversionError,
    time_to_milliseconds as real_time_to_milliseconds,
)
from plugins.modules.purefb_bucket_lifecycle import (
    main,
    _context_kwargs,
    _current_state,
    _get_bucket,
    _get_rule,
    _tags_param,
)

DAY = 86400000
MODULE = "plugins.modules.purefb_bucket_lifecycle."
MOD = "plugins.modules.purefb_bucket_lifecycle"

# The messages of the array
NO_BUCKET = "Bucket does not exist."
NO_BUCKET_MATCH = "Bucket was not found."
NO_REALM = "Realm does not exist."
NO_RULE = "Lifecycle rule does not exist."
NO_NAME = "Missing or invalid parameter."
MANY_NAMES = "Cannot process more than one name at a time."
MANY_RULES = "Cannot process more than one Rule at a time."
MANY_BUCKETS = "Cannot specify more than one bucket at a time."
REFUSED = "Operation not permitted."
# What every request answers for a context that names no array of the fleet
NOT_IN_FLEET = "Cannot find array in fleet"
# What state=present says about a value that is not the name of one bucket or
# of one rule
ONE_BUCKET = (
    "bucket {0} holds a comma or a *, which the array reads as a separator of "
    "names and as a pattern. Give the name of one bucket."
)
ONE_RULE = (
    "name {0} holds a comma, which the array reads as a separator of names. "
    "Give the name of one lifecycle rule."
)


@pytest.fixture(autouse=True)
def read_the_answers_of_the_array():
    """The module tells a missing bucket from a refused read by the message of
    the array, so the two shared helpers that read it are the real ones.
    """
    with patch(MODULE + "get_error_message", side_effect=real_get_error_message), patch(
        MODULE + "context_not_in_fleet", side_effect=real_context_not_in_fleet
    ):
        yield


def _base_params(**overrides):
    params = {
        "bucket": "bkt",
        "name": "rule1",
        "state": "present",
        "enabled": None,
        "prefix": None,
        "tags": None,
        "keep_previous_for": None,
        "keep_previous_versions_count": None,
        "keep_current_for": None,
        "keep_current_until": None,
        "abort_uploads_after": None,
        "context": "",
    }
    params.update(overrides)
    return params


def _response(status_code=200, items=None, message=None):
    response = Mock()
    response.status_code = status_code
    response.items = items if items is not None else []
    response.errors = []
    if message:
        error = Mock()
        error.message = message
        response.errors = [error]
    return response


def _tag(key, value):
    tag = Mock()
    tag.key = key
    tag.value = value
    return tag


def _existing_rule(**overrides):
    """A BucketLifecyclePolicyRule as the array returns it."""
    rule_filter = Mock()
    rule_filter.prefix = overrides.pop("prefix", "logs/")
    rule_filter.tags = overrides.pop("tags", [])
    rule = Mock()
    rule.name = "rule1"
    rule.filter = rule_filter
    rule.enabled = True
    rule.keep_previous_version_for = 2 * DAY
    rule.keep_previous_versions_count = 3
    rule.keep_current_version_for = None
    rule.keep_current_version_until = None
    rule.abort_incomplete_multipart_uploads_after = None
    for key, value in overrides.items():
        setattr(rule, key, value)
    return rule


def _module(params, check_mode=False):
    module = Mock()
    module.exit_json = Mock(side_effect=SystemExit)
    module.fail_json = Mock(side_effect=SystemExit)
    module.warn = Mock()
    module.params = params
    module.check_mode = check_mode
    return module


def _blade(rule=None, bucket_exists=True, rule_status=200):
    blade = Mock()
    blade.get_versions.return_value.items = ["2.29", "2.30"]
    blade.get_fleets.return_value = _response(200, [])
    bucket = Mock()
    bucket.name = "bkt"
    if bucket_exists:
        blade.get_buckets.return_value = _response(200, [bucket])
    else:
        blade.get_buckets.return_value = _response(400, message=NO_BUCKET)
    blade.get_buckets_lifecycle_policies_rules.return_value = _response(
        rule_status, [rule] if rule else []
    )
    blade.post_buckets_lifecycle_policies_rules.return_value = _response(200)
    blade.patch_buckets_lifecycle_policies_rules.return_value = _response(200)
    blade.delete_buckets_lifecycle_policies_rules.return_value = _response(200)
    return blade


def _run(module, blade, loose_version_gt=False):
    """Run main() with the module-level collaborators patched.

    module.login stands in for get_system. The durations are read by the
    function of the collection, which says what is no duration.
    """
    module.login = Mock(return_value=blade)
    with patch(MODULE + "AnsibleModule", return_value=module), patch(
        MODULE + "get_system", module.login
    ), patch(MODULE + "LooseVersion") as mock_loose_version, patch(
        MODULE + "time_to_milliseconds", side_effect=real_time_to_milliseconds
    ), patch(
        MODULE + "TimeConversionError", RealTimeConversionError, create=True
    ), patch(
        MODULE + "BucketLifecyclePolicyRulePost"
    ) as mock_post, patch(
        MODULE + "BucketLifecyclePolicyRulePatch"
    ) as mock_patch, patch(
        MODULE + "BucketLifecyclePolicyRuleFilter"
    ) as mock_filter, patch(
        MODULE + "ObjectStoreTag", side_effect=lambda key, value: (key, value)
    ), patch(
        MODULE + "HAS_PYPURECLIENT", True
    ):
        mock_loose_version.return_value.__gt__ = Mock(return_value=loose_version_gt)
        mock_filter.side_effect = lambda **kwargs: kwargs
        try:
            main()
        except SystemExit:
            pass
    return mock_post, mock_patch


class TestPurefbBucketLifecycle:
    """Test cases for purefb_bucket_lifecycle module"""

    # ---------------- helper-function unit tests ----------------

    def test_context_kwargs(self):
        module = Mock()
        module.params = {"context": ""}
        assert _context_kwargs(module) == {}
        module.params = {"context": "peer1"}
        assert _context_kwargs(module) == {"context_names": ["peer1"]}

    def test_tags_param_sorted_pairs(self):
        module = Mock()
        module.params = {"tags": None}
        assert _tags_param(module) is None
        module.params = {
            "tags": [{"key": "team", "value": "ops"}, {"key": "env", "value": "dev"}]
        }
        assert _tags_param(module) == [("env", "dev"), ("team", "ops")]

    def test_current_state_normalises_unset_values(self):
        rule = _existing_rule(tags=[_tag("team", "ops"), _tag("env", "dev")])
        state = _current_state(rule)
        assert state["prefix"] == "logs/"
        assert state["tags"] == [("env", "dev"), ("team", "ops")]
        assert state["keep_previous_version_for"] == 2 * DAY
        assert state["keep_previous_versions_count"] == 3
        assert state["keep_current_version_for"] == 0
        assert state["keep_current_version_until"] == 0
        assert state["abort_incomplete_multipart_uploads_after"] == 0
        assert state["enabled"] is True

    def test_current_state_without_filter(self):
        rule = _existing_rule()
        rule.filter = None
        state = _current_state(rule)
        assert state["prefix"] is None
        assert state["tags"] == []

    def test_get_rule_returns_item_or_none(self):
        module = _module(_base_params())
        blade = Mock()
        rule = _existing_rule()
        blade.get_buckets_lifecycle_policies_rules.return_value = _response(200, [rule])
        assert _get_rule(module, blade) is rule
        blade.get_buckets_lifecycle_policies_rules.assert_called_once_with(
            bucket_names=["bkt"], names=["rule1"]
        )
        blade.get_buckets_lifecycle_policies_rules.return_value = _response(200, [])
        assert _get_rule(module, blade) is None

    def test_get_rule_fails_on_api_error(self):
        module = _module(_base_params())
        blade = Mock()
        blade.get_buckets_lifecycle_policies_rules.return_value = _response(400)
        try:
            _get_rule(module, blade)
        except SystemExit:
            pass
        module.fail_json.assert_called_once()
        assert "Failed to read lifecycle rule" in module.fail_json.call_args[1]["msg"]

    def test_get_rule_passes_context(self):
        module = _module(_base_params(context="peer1"))
        blade = Mock()
        blade.get_buckets_lifecycle_policies_rules.return_value = _response(200, [])
        _get_rule(module, blade)
        blade.get_buckets_lifecycle_policies_rules.assert_called_once_with(
            bucket_names=["bkt"], names=["rule1"], context_names=["peer1"]
        )

    # ---------------- create ----------------

    def test_create_rule_with_prefix_and_durations(self):
        module = _module(
            _base_params(
                prefix="logs/",
                keep_previous_for="2d",
                keep_previous_versions_count=3,
                keep_current_for="30d",
                abort_uploads_after="1w",
            )
        )
        blade = _blade()
        mock_post, mock_patch = _run(module, blade)

        mock_post.assert_called_once_with(
            keep_previous_version_for=2 * DAY,
            keep_current_version_for=30 * DAY,
            abort_incomplete_multipart_uploads_after=7 * DAY,
            keep_previous_versions_count=3,
            filter={"prefix": "logs/"},
        )
        blade.post_buckets_lifecycle_policies_rules.assert_called_once_with(
            bucket_names=["bkt"], names=["rule1"], rule=mock_post.return_value
        )
        blade.patch_buckets_lifecycle_policies_rules.assert_not_called()
        mock_patch.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_create_rule_with_tags(self):
        module = _module(
            _base_params(
                tags=[{"key": "team", "value": "ops"}, {"key": "env", "value": "dev"}],
                keep_previous_for="1d",
            )
        )
        blade = _blade()
        mock_post, dummy = _run(module, blade)

        mock_post.assert_called_once_with(
            keep_previous_version_for=DAY,
            filter={"tags": [("env", "dev"), ("team", "ops")]},
        )
        assert module.exit_json.call_args[1]["changed"] is True

    def test_create_rule_with_until_confirms_date(self):
        module = _module(_base_params(keep_current_until="2030-01-01"))
        blade = _blade()
        mock_post, dummy = _run(module, blade)

        mock_post.assert_called_once_with(keep_current_version_until=1893456000000)
        blade.post_buckets_lifecycle_policies_rules.assert_called_once_with(
            bucket_names=["bkt"],
            names=["rule1"],
            rule=mock_post.return_value,
            confirm_date=True,
        )
        module.warn.assert_not_called()

    def test_create_rule_past_date_warns(self):
        module = _module(_base_params(keep_current_until="2001-01-01"))
        blade = _blade()
        _run(module, blade)
        module.warn.assert_called_once()
        blade.post_buckets_lifecycle_policies_rules.assert_called_once()

    def test_create_rule_bad_date_fails(self):
        module = _module(_base_params(keep_current_until="01/01/2030"))
        blade = _blade()
        _run(module, blade)
        module.fail_json.assert_called_once()
        assert "YYYY-MM-DD" in module.fail_json.call_args[1]["msg"]
        blade.post_buckets_lifecycle_policies_rules.assert_not_called()

    def test_create_disabled_rule_posts_then_patches(self):
        module = _module(_base_params(keep_previous_for="2d", enabled=False))
        blade = _blade()
        mock_post, mock_patch = _run(module, blade)

        mock_post.assert_called_once_with(keep_previous_version_for=2 * DAY)
        mock_patch.assert_called_once_with(enabled=False)
        blade.patch_buckets_lifecycle_policies_rules.assert_called_once_with(
            bucket_names=["bkt"], names=["rule1"], rule=mock_patch.return_value
        )
        assert module.exit_json.call_args[1]["changed"] is True

    def test_create_disabled_rule_patch_failure_fails(self):
        module = _module(_base_params(keep_previous_for="2d", enabled=False))
        blade = _blade()
        blade.patch_buckets_lifecycle_policies_rules.return_value = _response(400)
        _run(module, blade)
        module.fail_json.assert_called_once()
        assert "could not be disabled" in module.fail_json.call_args[1]["msg"]

    def test_create_rule_check_mode_skips_post(self):
        module = _module(_base_params(keep_previous_for="2d"), check_mode=True)
        blade = _blade()
        _run(module, blade)
        blade.post_buckets_lifecycle_policies_rules.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_create_rule_without_retention_fails(self):
        module = _module(_base_params(prefix="logs/"))
        blade = _blade()
        _run(module, blade)
        module.fail_json.assert_called_once()
        assert "At least one of" in module.fail_json.call_args[1]["msg"]
        blade.post_buckets_lifecycle_policies_rules.assert_not_called()

    def test_create_rule_api_error_fails(self):
        module = _module(_base_params(keep_previous_for="2d"))
        blade = _blade()
        blade.post_buckets_lifecycle_policies_rules.return_value = _response(400)
        _run(module, blade)
        module.fail_json.assert_called_once()
        assert "Failed to create lifecycle rule" in module.fail_json.call_args[1]["msg"]

    def test_create_rule_with_context(self):
        module = _module(_base_params(keep_previous_for="2d", context="peer1"))
        blade = _blade()
        mock_post, dummy = _run(module, blade)
        blade.get_buckets.assert_called_once_with(
            names=["bkt"], context_names=["peer1"]
        )
        blade.post_buckets_lifecycle_policies_rules.assert_called_once_with(
            bucket_names=["bkt"],
            names=["rule1"],
            rule=mock_post.return_value,
            context_names=["peer1"],
        )

    # ---------------- update ----------------

    def test_update_sends_only_changed_duration(self):
        module = _module(
            _base_params(
                prefix="logs/", keep_previous_for="3d", keep_previous_versions_count=3
            )
        )
        blade = _blade(rule=_existing_rule())
        dummy, mock_patch = _run(module, blade)

        mock_patch.assert_called_once_with(keep_previous_version_for=3 * DAY)
        blade.patch_buckets_lifecycle_policies_rules.assert_called_once_with(
            bucket_names=["bkt"], names=["rule1"], rule=mock_patch.return_value
        )
        assert module.exit_json.call_args[1]["changed"] is True

    def test_update_idempotent_when_nothing_differs(self):
        module = _module(
            _base_params(
                prefix="logs/",
                keep_previous_for="2d",
                keep_previous_versions_count=3,
                tags=[{"key": "team", "value": "ops"}, {"key": "env", "value": "dev"}],
            )
        )
        rule = _existing_rule(tags=[_tag("env", "dev"), _tag("team", "ops")])
        blade = _blade(rule=rule)
        dummy, mock_patch = _run(module, blade)

        mock_patch.assert_not_called()
        blade.patch_buckets_lifecycle_policies_rules.assert_not_called()
        blade.post_buckets_lifecycle_policies_rules.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    def test_update_omitted_options_leave_rule_unchanged(self):
        module = _module(_base_params())
        blade = _blade(rule=_existing_rule(tags=[_tag("env", "dev")]))
        dummy, mock_patch = _run(module, blade)
        mock_patch.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    def test_update_tags_resends_whole_filter(self):
        module = _module(_base_params(tags=[{"key": "env", "value": "prod"}]))
        blade = _blade(rule=_existing_rule(tags=[_tag("env", "dev")]))
        dummy, mock_patch = _run(module, blade)

        mock_patch.assert_called_once_with(
            filter={"prefix": "logs/", "tags": [("env", "prod")]}
        )
        assert module.exit_json.call_args[1]["changed"] is True

    def test_update_prefix_preserves_tags(self):
        module = _module(_base_params(prefix="archive/"))
        blade = _blade(rule=_existing_rule(tags=[_tag("env", "dev")]))
        dummy, mock_patch = _run(module, blade)

        mock_patch.assert_called_once_with(
            filter={"prefix": "archive/", "tags": [("env", "dev")]}
        )

    def test_update_clear_tags_sends_empty_list(self):
        module = _module(_base_params(tags=[]))
        blade = _blade(rule=_existing_rule(tags=[_tag("env", "dev")]))
        dummy, mock_patch = _run(module, blade)

        mock_patch.assert_called_once_with(filter={"prefix": "logs/", "tags": []})

    def test_update_disable_rule(self):
        module = _module(_base_params(enabled=False))
        blade = _blade(rule=_existing_rule())
        dummy, mock_patch = _run(module, blade)

        mock_patch.assert_called_once_with(enabled=False)
        assert module.exit_json.call_args[1]["changed"] is True

    def test_update_omitted_enabled_keeps_disabled_rule_disabled(self):
        module = _module(_base_params(prefix="archive/"))
        blade = _blade(rule=_existing_rule(enabled=False))
        dummy, mock_patch = _run(module, blade)

        mock_patch.assert_called_once_with(filter={"prefix": "archive/"})
        assert "enabled" not in mock_patch.call_args[1]
        assert module.exit_json.call_args[1]["changed"] is True

    def test_update_omitted_enabled_on_disabled_rule_is_noop(self):
        module = _module(_base_params())
        blade = _blade(rule=_existing_rule(enabled=False))
        dummy, mock_patch = _run(module, blade)
        mock_patch.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    def test_update_enable_rule_explicitly(self):
        module = _module(_base_params(enabled=True))
        blade = _blade(rule=_existing_rule(enabled=False))
        dummy, mock_patch = _run(module, blade)

        mock_patch.assert_called_once_with(enabled=True)
        assert module.exit_json.call_args[1]["changed"] is True

    def test_update_enabled_true_on_enabled_rule_is_noop(self):
        module = _module(_base_params(enabled=True))
        blade = _blade(rule=_existing_rule())
        dummy, mock_patch = _run(module, blade)
        mock_patch.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    def test_create_rule_enabled_true_does_not_patch(self):
        module = _module(_base_params(keep_previous_for="2d", enabled=True))
        blade = _blade()
        mock_post, mock_patch = _run(module, blade)
        mock_post.assert_called_once_with(keep_previous_version_for=2 * DAY)
        mock_patch.assert_not_called()
        blade.patch_buckets_lifecycle_policies_rules.assert_not_called()

    def test_update_until_confirms_date(self):
        module = _module(_base_params(keep_current_until="2030-01-01"))
        blade = _blade(rule=_existing_rule())
        dummy, mock_patch = _run(module, blade)

        mock_patch.assert_called_once_with(keep_current_version_until=1893456000000)
        blade.patch_buckets_lifecycle_policies_rules.assert_called_once_with(
            bucket_names=["bkt"],
            names=["rule1"],
            rule=mock_patch.return_value,
            confirm_date=True,
        )

    def test_update_until_idempotent(self):
        module = _module(_base_params(keep_current_until="2030-01-01"))
        blade = _blade(rule=_existing_rule(keep_current_version_until=1893456000000))
        dummy, mock_patch = _run(module, blade)
        mock_patch.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    def test_update_count_changed(self):
        module = _module(
            _base_params(keep_previous_for="2d", keep_previous_versions_count=5)
        )
        blade = _blade(rule=_existing_rule())
        dummy, mock_patch = _run(module, blade)
        mock_patch.assert_called_once_with(keep_previous_versions_count=5)

    def test_update_check_mode_skips_patch(self):
        module = _module(_base_params(enabled=False), check_mode=True)
        blade = _blade(rule=_existing_rule())
        _run(module, blade)
        blade.patch_buckets_lifecycle_policies_rules.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_update_api_error_fails(self):
        module = _module(_base_params(enabled=False))
        blade = _blade(rule=_existing_rule())
        blade.patch_buckets_lifecycle_policies_rules.return_value = _response(400)
        _run(module, blade)
        module.fail_json.assert_called_once()
        assert "Failed to update lifecycle rule" in module.fail_json.call_args[1]["msg"]

    # ---------------- delete ----------------

    def test_delete_rule(self):
        module = _module(_base_params(state="absent"))
        blade = _blade(rule=_existing_rule())
        _run(module, blade)
        blade.delete_buckets_lifecycle_policies_rules.assert_called_once_with(
            bucket_names=["bkt"], names=["rule1"]
        )
        assert module.exit_json.call_args[1]["changed"] is True

    def test_delete_missing_rule_is_noop(self):
        module = _module(_base_params(state="absent"))
        blade = _blade()
        _run(module, blade)
        blade.delete_buckets_lifecycle_policies_rules.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    def test_delete_check_mode_skips_call(self):
        module = _module(_base_params(state="absent"), check_mode=True)
        blade = _blade(rule=_existing_rule())
        _run(module, blade)
        blade.delete_buckets_lifecycle_policies_rules.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_delete_api_error_fails(self):
        module = _module(_base_params(state="absent"))
        blade = _blade(rule=_existing_rule())
        blade.delete_buckets_lifecycle_policies_rules.return_value = _response(400)
        _run(module, blade)
        module.fail_json.assert_called_once()
        assert "Failed to delete lifecycle rule" in module.fail_json.call_args[1]["msg"]

    # ---------------- guards ----------------

    def test_fails_on_unsupported_api_version(self):
        module = _module(_base_params(keep_previous_for="2d"))
        blade = _blade()
        blade.get_versions.return_value.items = ["2.17", "2.28"]
        _run(module, blade, loose_version_gt=True)
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "REST version not supported" in msg
        assert "purefb_lifecycle" in msg
        blade.get_buckets.assert_not_called()
        blade.post_buckets_lifecycle_policies_rules.assert_not_called()

    def test_fails_when_bucket_missing(self):
        module = _module(_base_params(keep_previous_for="2d"))
        blade = _blade(bucket_exists=False)
        _run(module, blade)
        module.fail_json.assert_called_once()
        assert "does not exist" in module.fail_json.call_args[1]["msg"]
        blade.get_buckets_lifecycle_policies_rules.assert_not_called()

    def test_fails_on_bad_duration_suffix(self):
        module = _module(_base_params(keep_previous_for="2h"))
        blade = _blade()
        _run(module, blade)
        module.fail_json.assert_called_once()
        assert "keep_previous_for" in module.fail_json.call_args[1]["msg"]

    def test_fails_on_too_many_tags(self):
        tags = [{"key": "k{0}".format(i), "value": "v"} for i in range(11)]
        module = _module(_base_params(tags=tags, keep_previous_for="2d"))
        blade = _blade()
        _run(module, blade)
        module.fail_json.assert_called_once()
        assert "At most 10 tags" in module.fail_json.call_args[1]["msg"]

    def test_fails_on_tag_key_length(self):
        for key in ["", "k" * 129]:
            module = _module(
                _base_params(tags=[{"key": key, "value": "v"}], keep_previous_for="2d")
            )
            blade = _blade()
            _run(module, blade)
            module.fail_json.assert_called_once()
            assert "1 to 128" in module.fail_json.call_args[1]["msg"]
            blade.post_buckets_lifecycle_policies_rules.assert_not_called()

    def test_tag_key_of_max_length_is_accepted(self):
        module = _module(
            _base_params(
                tags=[{"key": "k" * 128, "value": "v"}], keep_previous_for="2d"
            )
        )
        blade = _blade()
        _run(module, blade)
        module.fail_json.assert_not_called()
        blade.post_buckets_lifecycle_policies_rules.assert_called_once()

    def test_fails_on_tags_with_abort(self):
        module = _module(
            _base_params(
                tags=[{"key": "env", "value": "dev"}],
                abort_uploads_after="1d",
                keep_previous_for="2d",
            )
        )
        blade = _blade()
        _run(module, blade)
        module.fail_json.assert_called_once()
        assert "abort_uploads_after" in module.fail_json.call_args[1]["msg"]
        blade.post_buckets_lifecycle_policies_rules.assert_not_called()

    def test_tags_with_zero_abort_allowed(self):
        module = _module(
            _base_params(
                tags=[{"key": "env", "value": "dev"}],
                abort_uploads_after="0d",
                keep_previous_for="2d",
            )
        )
        blade = _blade()
        mock_post, dummy = _run(module, blade)
        module.fail_json.assert_not_called()
        mock_post.assert_called_once_with(
            keep_previous_version_for=2 * DAY, filter={"tags": [("env", "dev")]}
        )

    # ---------------- tags and an upload abort on an existing rule ----------------

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("tags", [None, []])
    def test_abort_on_a_tagged_rule_fails_before_any_write(self, tags, check_mode):
        """The array judges the abort by the tags the rule has, also when the
        same request removes them; check mode must not report a change"""
        module = _module(
            _base_params(tags=tags, abort_uploads_after="1d"), check_mode=check_mode
        )
        blade = _blade(rule=_existing_rule(tags=[_tag("env", "dev")]))
        dummy, mock_patch = _run(module, blade)

        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert msg.startswith(
            "abort_uploads_after cannot be set on lifecycle rule rule1 for "
            "bucket bkt while the rule has tags"
        )
        assert "separate task" in msg
        module.exit_json.assert_not_called()
        mock_patch.assert_not_called()
        blade.patch_buckets_lifecycle_policies_rules.assert_not_called()

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_tags_on_a_rule_with_an_abort_fail_before_any_write(self, check_mode):
        module = _module(
            _base_params(tags=[{"key": "env", "value": "dev"}]), check_mode=check_mode
        )
        blade = _blade(
            rule=_existing_rule(abort_incomplete_multipart_uploads_after=DAY)
        )
        dummy, mock_patch = _run(module, blade)

        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert msg.startswith(
            "tags cannot be set on lifecycle rule rule1 for bucket bkt while "
            "the rule has abort_uploads_after set"
        )
        assert "abort_uploads_after to 0d in the same task" in msg
        module.exit_json.assert_not_called()
        mock_patch.assert_not_called()
        blade.patch_buckets_lifecycle_policies_rules.assert_not_called()

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_tags_replace_the_abort_in_one_task(self, check_mode):
        """Removing the abort and adding tags in one request is accepted"""
        module = _module(
            _base_params(
                tags=[{"key": "env", "value": "dev"}], abort_uploads_after="0d"
            ),
            check_mode=check_mode,
        )
        blade = _blade(
            rule=_existing_rule(abort_incomplete_multipart_uploads_after=DAY)
        )
        dummy, mock_patch = _run(module, blade)

        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True
        if check_mode:
            blade.patch_buckets_lifecycle_policies_rules.assert_not_called()
        else:
            mock_patch.assert_called_once_with(
                abort_incomplete_multipart_uploads_after=0,
                filter={"prefix": "logs/", "tags": [("env", "dev")]},
            )

    @pytest.mark.parametrize(
        "rule_tags, rule_abort, params",
        [
            # a tagged rule: nothing to remove, the tags it has, both
            ([("env", "dev")], None, {"abort_uploads_after": "0d"}),
            ([("env", "dev")], None, {"tags": [{"key": "env", "value": "dev"}]}),
            (
                [("env", "dev")],
                None,
                {"tags": [{"key": "env", "value": "dev"}], "abort_uploads_after": "0d"},
            ),
            # a rule with an abort: the abort it has, no tags, both
            ([], DAY, {"abort_uploads_after": "1d"}),
            ([], DAY, {"tags": []}),
            ([], DAY, {"tags": [], "abort_uploads_after": "1d"}),
            # a rule holding both, however it came to be: its own values
            ([("env", "dev")], DAY, {"abort_uploads_after": "1d"}),
            ([("env", "dev")], DAY, {"tags": [{"key": "env", "value": "dev"}]}),
        ],
    )
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_rule_as_it_stands_is_never_refused(
        self, rule_tags, rule_abort, params, check_mode
    ):
        module = _module(_base_params(**params), check_mode=check_mode)
        rule = _existing_rule(
            tags=[_tag(key, value) for key, value in rule_tags],
            abort_incomplete_multipart_uploads_after=rule_abort,
        )
        blade = _blade(rule=rule)
        dummy, mock_patch = _run(module, blade)

        module.fail_json.assert_not_called()
        mock_patch.assert_not_called()
        blade.patch_buckets_lifecycle_policies_rules.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    def test_abort_changed_on_a_rule_without_tags(self):
        module = _module(_base_params(abort_uploads_after="2d"))
        blade = _blade(
            rule=_existing_rule(abort_incomplete_multipart_uploads_after=DAY)
        )
        dummy, mock_patch = _run(module, blade)

        module.fail_json.assert_not_called()
        mock_patch.assert_called_once_with(
            abort_incomplete_multipart_uploads_after=2 * DAY
        )
        assert module.exit_json.call_args[1]["changed"] is True

    def test_other_settings_of_a_tagged_rule_can_change(self):
        module = _module(_base_params(keep_previous_for="3d", enabled=False))
        blade = _blade(rule=_existing_rule(tags=[_tag("env", "dev")]))
        dummy, mock_patch = _run(module, blade)

        module.fail_json.assert_not_called()
        mock_patch.assert_called_once_with(
            keep_previous_version_for=3 * DAY, enabled=False
        )
        assert module.exit_json.call_args[1]["changed"] is True

    def test_fails_on_duplicate_tag_keys(self):
        tags = [{"key": "env", "value": "a"}, {"key": "env", "value": "b"}]
        module = _module(_base_params(tags=tags, keep_previous_for="2d"))
        blade = _blade()
        _run(module, blade)
        module.fail_json.assert_called_once()
        assert "unique" in module.fail_json.call_args[1]["msg"]

    def test_fails_on_count_out_of_range(self):
        module = _module(
            _base_params(keep_previous_for="2d", keep_previous_versions_count=101)
        )
        blade = _blade()
        _run(module, blade)
        module.fail_json.assert_called_once()
        assert "between 1 and 100" in module.fail_json.call_args[1]["msg"]

    def test_fails_on_long_prefix(self):
        module = _module(_base_params(prefix="x" * 1025, keep_previous_for="2d"))
        blade = _blade()
        _run(module, blade)
        module.fail_json.assert_called_once()
        assert "prefix" in module.fail_json.call_args[1]["msg"]

    def test_fails_without_sdk(self):
        module = _module(_base_params(keep_previous_for="2d"))
        with patch(MODULE + "AnsibleModule", return_value=module), patch(
            MODULE + "HAS_PYPURECLIENT", False
        ):
            try:
                main()
            except SystemExit:
                pass
        module.fail_json.assert_called_once()
        assert "py-pure-client" in module.fail_json.call_args[1]["msg"]

    def test_fleet_member_defaults_context_to_local_array(self):
        module = _module(_base_params(keep_previous_for="2d"))
        blade = _blade()
        blade.get_fleets.return_value = _response(200, [Mock()])
        local_array = Mock()
        local_array.name = "local-fb"
        blade.get_arrays.return_value.status_code = 200
        blade.get_arrays.return_value.items = [local_array]
        _run(module, blade)
        assert module.params["context"] == "local-fb"
        blade.post_buckets_lifecycle_policies_rules.assert_called_once()
        assert blade.post_buckets_lifecycle_policies_rules.call_args[1][
            "context_names"
        ] == ["local-fb"]

    # ---------------- clearing and switching ----------------

    def test_update_clear_prefix_sends_empty_string(self):
        module = _module(_base_params(prefix=""))
        blade = _blade(rule=_existing_rule())
        dummy, mock_patch = _run(module, blade)
        mock_patch.assert_called_once_with(filter={"prefix": ""})
        assert module.exit_json.call_args[1]["changed"] is True

    def test_update_empty_prefix_on_rule_without_prefix_is_noop(self):
        module = _module(_base_params(prefix=""))
        blade = _blade(rule=_existing_rule(prefix=None))
        dummy, mock_patch = _run(module, blade)
        mock_patch.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    def test_update_zero_duration_clears_it(self):
        module = _module(_base_params(abort_uploads_after="0d"))
        blade = _blade(
            rule=_existing_rule(abort_incomplete_multipart_uploads_after=DAY)
        )
        dummy, mock_patch = _run(module, blade)
        mock_patch.assert_called_once_with(abort_incomplete_multipart_uploads_after=0)

    def test_update_zero_duration_on_unset_is_noop(self):
        module = _module(_base_params(abort_uploads_after="0d"))
        blade = _blade(rule=_existing_rule())
        dummy, mock_patch = _run(module, blade)
        mock_patch.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    def test_update_for_replaces_until(self):
        module = _module(_base_params(keep_current_for="45d"))
        blade = _blade(rule=_existing_rule(keep_current_version_until=1893456000000))
        dummy, mock_patch = _run(module, blade)
        mock_patch.assert_called_once_with(
            keep_current_version_for=45 * DAY, keep_current_version_until=0
        )
        blade.patch_buckets_lifecycle_policies_rules.assert_called_once_with(
            bucket_names=["bkt"], names=["rule1"], rule=mock_patch.return_value
        )

    def test_update_until_replaces_for(self):
        module = _module(_base_params(keep_current_until="2030-01-01"))
        blade = _blade(rule=_existing_rule(keep_current_version_for=30 * DAY))
        dummy, mock_patch = _run(module, blade)
        mock_patch.assert_called_once_with(
            keep_current_version_until=1893456000000, keep_current_version_for=0
        )
        assert (
            blade.patch_buckets_lifecycle_policies_rules.call_args[1]["confirm_date"]
            is True
        )

    def test_create_zero_duration_is_not_sent(self):
        module = _module(_base_params(keep_previous_for="2d", abort_uploads_after="0d"))
        blade = _blade()
        mock_post, dummy = _run(module, blade)
        mock_post.assert_called_once_with(keep_previous_version_for=2 * DAY)

    def test_tags_allowed_with_keep_current_for(self):
        module = _module(
            _base_params(tags=[{"key": "env", "value": "dev"}], keep_current_for="10d")
        )
        blade = _blade()
        mock_post, dummy = _run(module, blade)
        mock_post.assert_called_once_with(
            keep_current_version_for=10 * DAY, filter={"tags": [("env", "dev")]}
        )
        module.fail_json.assert_not_called()


# ---------------- buckets in a realm ----------------

REALM_BUCKET = "realm1::bkt"
OTHER_REALM_BUCKET = "realm2::bkt"
BOTH_BUCKETS = ["bkt", REALM_BUCKET]
# (the bucket a task names, another bucket with the same leaf name): outside and
# inside a realm in both directions, and in two realms
NAMESAKES = [
    ("bkt", REALM_BUCKET),
    (REALM_BUCKET, "bkt"),
    (REALM_BUCKET, OTHER_REALM_BUCKET),
]


def _array(buckets, scope=None, realms=()):
    """A blade that resolves bucket names the way the array does.

    ``buckets`` maps the name of each bucket the array holds to its rules by
    rule name. A bucket in a realm is named realm::bucket and answers to that
    name only, so "bkt", "realm1::bkt" and "realm2::bkt" are three buckets.
    A lookup of a name the array does not hold answers 400, whether the name
    is unknown, in a realm that does not exist, or the bare name of a bucket
    that lives in a realm. A rule name the bucket does not have answers 200
    with no items. Without names, every bucket is listed. A rule call on a
    bucket the array does not hold is refused here as the REST reference
    describes; the module never sends one, it stops at the bucket lookup.

    Names are read the way the array reads them. A bucket name is matched
    whatever its letter case and the blanks around it, a comma separates
    names and an empty one is dropped, and * is a pattern: a read of buckets
    answers with every bucket that matches, or with "was not found". The
    rule requests take one bucket name; a pattern there stands for the
    buckets it matches in a read, and for the bucket it matches in a
    request that writes when that is exactly one. A rule name is read
    whatever its letter case, so a read answers with every rule of the
    bucket whose name differs from it by letter case alone, and a * in it
    is a character like any other, never a pattern. A rule is deleted under
    its own spelling only, and one rule at a time; a delete removes the rule
    from ``buckets``.

    ``scope`` is the realm of a realm-scoped administrator: a bucket
    outside of it is answered like a missing one and its realm is listed as
    nothing. ``realms`` are realms without a bucket.
    """
    blade = Mock()
    blade.get_versions.return_value.items = ["2.29", "2.30"]
    blade.get_fleets.return_value = _response(200, [])

    def shown(stored):
        return scope is None or stored.lower().startswith(scope.lower() + "::")

    def elements(names):
        return [part.strip() for part in ",".join(names).split(",") if part.strip()]

    def match(wanted):
        """The stored names of the buckets one name stands for"""
        if "*" in wanted:
            return sorted(
                stored
                for stored in buckets
                if fnmatchcase(stored.lower(), wanted.lower()) and shown(stored)
            )
        return [
            stored
            for stored in buckets
            if stored.lower() == wanted.lower() and shown(stored)
        ]

    def get_buckets(names=None, **kwargs):
        if names is None:
            names = list(buckets)
        wanted = elements(names)
        if not wanted:
            return _response(400, message=NO_NAME)
        items = []
        for name in wanted:
            found = match(name)
            if not found:
                return _response(
                    400, message=NO_BUCKET_MATCH if "*" in name else NO_BUCKET
                )
            for stored in found:
                bucket = Mock()
                bucket.name = stored
                items.append(bucket)
        return _response(200, items)

    def scope_of(bucket_names, reading):
        """The buckets a rule request is about, or the refusal of the array"""
        wanted = elements(bucket_names)
        if not wanted:
            return None, _response(400, message=NO_NAME)
        if len(wanted) > 1:
            return None, _response(400, message=MANY_NAMES)
        found = match(wanted[0])
        if not found:
            return None, _response(
                400, message=NO_BUCKET_MATCH if "*" in wanted[0] else NO_BUCKET
            )
        if len(found) > 1 and not reading:
            return None, _response(400, message=MANY_BUCKETS)
        return found, None

    def get_rules(bucket_names, names, **kwargs):
        found, refused = scope_of(bucket_names, reading=True)
        if refused:
            return refused
        items = []
        for stored in found:
            rules = buckets[stored]
            for name in elements(names):
                items.extend(
                    rules[key] for key in sorted(rules) if key.lower() == name.lower()
                )
        return _response(200, items)

    def write_rule(bucket_names, **kwargs):
        found, refused = scope_of(bucket_names, reading=False)
        return refused or _response(200)

    def delete_rule(bucket_names, names, **kwargs):
        found, refused = scope_of(bucket_names, reading=False)
        if refused:
            return refused
        wanted = elements(names)
        if len(wanted) != 1:
            return _response(400, message=MANY_RULES if wanted else NO_NAME)
        if wanted[0] not in buckets[found[0]]:
            return _response(400, message=NO_RULE)
        del buckets[found[0]][wanted[0]]
        return _response(200)

    def get_realms(names, **kwargs):
        wanted = names[0].strip().lower()
        known = set(realm.lower() for realm in realms)
        known.update(name.split("::")[0].lower() for name in buckets if "::" in name)
        if wanted not in known:
            return _response(400, message=NO_REALM)
        if scope is not None and wanted != scope.lower():
            return _response(200, [])
        realm = Mock()
        realm.name = wanted
        return _response(200, [realm])

    blade.get_buckets = Mock(side_effect=get_buckets)
    blade.get_realms = Mock(side_effect=get_realms)
    blade.get_buckets_lifecycle_policies_rules = Mock(side_effect=get_rules)
    blade.post_buckets_lifecycle_policies_rules = Mock(side_effect=write_rule)
    blade.patch_buckets_lifecycle_policies_rules = Mock(side_effect=write_rule)
    blade.delete_buckets_lifecycle_policies_rules = Mock(side_effect=delete_rule)
    return blade


def _bucket_names_sent(blade):
    """Every bucket name the module sent to the array, whatever the call."""
    sent = set()
    for call in blade.get_buckets.call_args_list:
        sent.update(call[1].get("names") or ["<every bucket>"])
    for method in (
        blade.get_buckets_lifecycle_policies_rules,
        blade.post_buckets_lifecycle_policies_rules,
        blade.patch_buckets_lifecycle_policies_rules,
        blade.delete_buckets_lifecycle_policies_rules,
    ):
        for call in method.call_args_list:
            sent.update(call[1]["bucket_names"])
    return sent


def _no_rule_written(blade):
    return not (
        blade.post_buckets_lifecycle_policies_rules.called
        or blade.patch_buckets_lifecycle_policies_rules.called
        or blade.delete_buckets_lifecycle_policies_rules.called
    )


class TestPurefbBucketLifecycleRealmBucket:
    """A bucket in a realm is addressed by its full name, realm::bucket"""

    # ---------------- lookups ----------------

    @pytest.mark.parametrize("bucket", BOTH_BUCKETS)
    def test_get_bucket_sends_the_name_as_given(self, bucket):
        module = _module(_base_params(bucket=bucket))
        blade = _array({"bkt": {}, REALM_BUCKET: {}})
        assert _get_bucket(module, blade).name == bucket
        blade.get_buckets.assert_called_once_with(names=[bucket])

    @pytest.mark.parametrize("bucket", ["bkt", "zznorealm::bkt", "realm1::other"])
    def test_get_bucket_never_falls_back_to_another_name(self, bucket):
        module = _module(_base_params(bucket=bucket))
        blade = _array({REALM_BUCKET: {}})
        assert _get_bucket(module, blade) is None
        blade.get_buckets.assert_called_once_with(names=[bucket])

    def test_get_rule_addresses_the_realm_bucket(self):
        module = _module(_base_params(bucket=REALM_BUCKET))
        rule = _existing_rule()
        blade = _array({"bkt": {}, REALM_BUCKET: {"rule1": rule}})
        assert _get_rule(module, blade) is rule
        blade.get_buckets_lifecycle_policies_rules.assert_called_once_with(
            bucket_names=[REALM_BUCKET], names=["rule1"]
        )

    def test_get_rule_of_realm_bucket_passes_context(self):
        module = _module(_base_params(bucket=REALM_BUCKET, context="peer1"))
        blade = _array({REALM_BUCKET: {}})
        assert _get_rule(module, blade) is None
        blade.get_buckets_lifecycle_policies_rules.assert_called_once_with(
            bucket_names=[REALM_BUCKET], names=["rule1"], context_names=["peer1"]
        )

    # ---------------- create ----------------

    @pytest.mark.parametrize("bucket", BOTH_BUCKETS)
    def test_create_sends_the_bucket_name_unchanged(self, bucket):
        module = _module(
            _base_params(
                bucket=bucket,
                prefix="logs/",
                keep_previous_for="2d",
                keep_previous_versions_count=3,
            )
        )
        blade = _array({"bkt": {}, REALM_BUCKET: {}})
        mock_post, dummy = _run(module, blade)

        blade.get_buckets.assert_called_once_with(names=[bucket])
        blade.get_buckets_lifecycle_policies_rules.assert_called_once_with(
            bucket_names=[bucket], names=["rule1"]
        )
        mock_post.assert_called_once_with(
            keep_previous_version_for=2 * DAY,
            keep_previous_versions_count=3,
            filter={"prefix": "logs/"},
        )
        blade.post_buckets_lifecycle_policies_rules.assert_called_once_with(
            bucket_names=[bucket], names=["rule1"], rule=mock_post.return_value
        )
        blade.patch_buckets_lifecycle_policies_rules.assert_not_called()
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_create_on_realm_bucket_with_date_confirms_date(self):
        module = _module(
            _base_params(bucket=REALM_BUCKET, keep_current_until="2030-01-01")
        )
        blade = _array({REALM_BUCKET: {}})
        mock_post, dummy = _run(module, blade)

        mock_post.assert_called_once_with(keep_current_version_until=1893456000000)
        blade.post_buckets_lifecycle_policies_rules.assert_called_once_with(
            bucket_names=[REALM_BUCKET],
            names=["rule1"],
            rule=mock_post.return_value,
            confirm_date=True,
        )
        assert module.exit_json.call_args[1]["changed"] is True

    def test_create_disabled_on_realm_bucket_posts_then_patches(self):
        module = _module(
            _base_params(bucket=REALM_BUCKET, keep_previous_for="2d", enabled=False)
        )
        blade = _array({"bkt": {}, REALM_BUCKET: {}})
        mock_post, mock_patch = _run(module, blade)

        mock_post.assert_called_once_with(keep_previous_version_for=2 * DAY)
        blade.post_buckets_lifecycle_policies_rules.assert_called_once_with(
            bucket_names=[REALM_BUCKET], names=["rule1"], rule=mock_post.return_value
        )
        mock_patch.assert_called_once_with(enabled=False)
        blade.patch_buckets_lifecycle_policies_rules.assert_called_once_with(
            bucket_names=[REALM_BUCKET], names=["rule1"], rule=mock_patch.return_value
        )
        assert _bucket_names_sent(blade) == {REALM_BUCKET}
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_create_on_realm_bucket_check_mode_writes_nothing(self):
        module = _module(
            _base_params(bucket=REALM_BUCKET, keep_previous_for="2d"), check_mode=True
        )
        blade = _array({REALM_BUCKET: {}})
        _run(module, blade)

        assert _no_rule_written(blade)
        assert _bucket_names_sent(blade) == {REALM_BUCKET}
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_create_on_realm_bucket_with_context(self):
        module = _module(
            _base_params(bucket=REALM_BUCKET, keep_previous_for="2d", context="peer1")
        )
        blade = _array({REALM_BUCKET: {}})
        mock_post, dummy = _run(module, blade)

        blade.get_buckets.assert_called_once_with(
            names=[REALM_BUCKET], context_names=["peer1"]
        )
        blade.get_buckets_lifecycle_policies_rules.assert_called_once_with(
            bucket_names=[REALM_BUCKET], names=["rule1"], context_names=["peer1"]
        )
        blade.post_buckets_lifecycle_policies_rules.assert_called_once_with(
            bucket_names=[REALM_BUCKET],
            names=["rule1"],
            rule=mock_post.return_value,
            context_names=["peer1"],
        )

    # ---------------- update ----------------

    @pytest.mark.parametrize("bucket", BOTH_BUCKETS)
    def test_update_sends_the_bucket_name_unchanged(self, bucket):
        module = _module(_base_params(bucket=bucket, keep_previous_for="3d"))
        blade = _array(
            {
                "bkt": {"rule1": _existing_rule()},
                REALM_BUCKET: {"rule1": _existing_rule()},
            }
        )
        dummy, mock_patch = _run(module, blade)

        mock_patch.assert_called_once_with(keep_previous_version_for=3 * DAY)
        blade.patch_buckets_lifecycle_policies_rules.assert_called_once_with(
            bucket_names=[bucket], names=["rule1"], rule=mock_patch.return_value
        )
        assert _bucket_names_sent(blade) == {bucket}
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_update_realm_rule_is_idempotent(self):
        module = _module(
            _base_params(
                bucket=REALM_BUCKET,
                prefix="logs/",
                keep_previous_for="2d",
                keep_previous_versions_count=3,
                tags=[{"key": "team", "value": "ops"}, {"key": "env", "value": "dev"}],
            )
        )
        rule = _existing_rule(tags=[_tag("env", "dev"), _tag("team", "ops")])
        blade = _array({REALM_BUCKET: {"rule1": rule}})
        dummy, mock_patch = _run(module, blade)

        mock_patch.assert_not_called()
        assert _no_rule_written(blade)
        assert _bucket_names_sent(blade) == {REALM_BUCKET}
        assert module.exit_json.call_args[1]["changed"] is False

    def test_update_realm_rule_check_mode_writes_nothing(self):
        module = _module(
            _base_params(bucket=REALM_BUCKET, enabled=False), check_mode=True
        )
        blade = _array({REALM_BUCKET: {"rule1": _existing_rule()}})
        _run(module, blade)

        assert _no_rule_written(blade)
        assert module.exit_json.call_args[1]["changed"] is True

    def test_update_realm_rule_until_confirms_date(self):
        module = _module(
            _base_params(bucket=REALM_BUCKET, keep_current_until="2030-01-01")
        )
        blade = _array({REALM_BUCKET: {"rule1": _existing_rule()}})
        dummy, mock_patch = _run(module, blade)

        mock_patch.assert_called_once_with(keep_current_version_until=1893456000000)
        blade.patch_buckets_lifecycle_policies_rules.assert_called_once_with(
            bucket_names=[REALM_BUCKET],
            names=["rule1"],
            rule=mock_patch.return_value,
            confirm_date=True,
        )

    # ---------------- delete ----------------

    @pytest.mark.parametrize("bucket", BOTH_BUCKETS)
    def test_delete_sends_the_bucket_name_unchanged(self, bucket):
        module = _module(_base_params(bucket=bucket, state="absent"))
        blade = _array(
            {
                "bkt": {"rule1": _existing_rule()},
                REALM_BUCKET: {"rule1": _existing_rule()},
            }
        )
        _run(module, blade)

        blade.delete_buckets_lifecycle_policies_rules.assert_called_once_with(
            bucket_names=[bucket], names=["rule1"]
        )
        assert _bucket_names_sent(blade) == {bucket}
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_delete_realm_rule_check_mode_writes_nothing(self):
        module = _module(
            _base_params(bucket=REALM_BUCKET, state="absent"), check_mode=True
        )
        blade = _array({REALM_BUCKET: {"rule1": _existing_rule()}})
        _run(module, blade)

        assert _no_rule_written(blade)
        assert module.exit_json.call_args[1]["changed"] is True

    def test_delete_missing_realm_rule_is_noop(self):
        module = _module(_base_params(bucket=REALM_BUCKET, state="absent"))
        blade = _array({REALM_BUCKET: {}})
        _run(module, blade)

        assert _no_rule_written(blade)
        assert _bucket_names_sent(blade) == {REALM_BUCKET}
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    # ---------------- the same leaf name outside the realm, in it, and in two realms ----------------

    @pytest.mark.parametrize("bucket, other", NAMESAKES)
    def test_same_rule_name_on_both_buckets_is_two_rules(self, bucket, other):
        # the request differs from the rule of this bucket and matches the other one
        module = _module(_base_params(bucket=bucket, keep_previous_for="9d"))
        blade = _array(
            {
                bucket: {"rule1": _existing_rule()},
                other: {"rule1": _existing_rule(keep_previous_version_for=9 * DAY)},
            }
        )
        dummy, mock_patch = _run(module, blade)

        mock_patch.assert_called_once_with(keep_previous_version_for=9 * DAY)
        blade.patch_buckets_lifecycle_policies_rules.assert_called_once_with(
            bucket_names=[bucket], names=["rule1"], rule=mock_patch.return_value
        )
        assert _bucket_names_sent(blade) == {bucket}
        assert module.exit_json.call_args[1]["changed"] is True

    @pytest.mark.parametrize("bucket, other", NAMESAKES)
    def test_rule_that_differs_only_on_the_other_bucket_is_unchanged(
        self, bucket, other
    ):
        # the request matches the rule of this bucket and differs from the other one
        module = _module(_base_params(bucket=bucket, keep_previous_for="2d"))
        blade = _array(
            {
                bucket: {"rule1": _existing_rule()},
                other: {"rule1": _existing_rule(keep_previous_version_for=9 * DAY)},
            }
        )
        _run(module, blade)

        assert _no_rule_written(blade)
        assert _bucket_names_sent(blade) == {bucket}
        assert module.exit_json.call_args[1]["changed"] is False

    @pytest.mark.parametrize("bucket, other", NAMESAKES)
    def test_delete_ignores_the_rule_of_the_other_bucket(self, bucket, other):
        module = _module(_base_params(bucket=bucket, state="absent"))
        blade = _array({bucket: {}, other: {"rule1": _existing_rule()}})
        _run(module, blade)

        assert _no_rule_written(blade)
        assert _bucket_names_sent(blade) == {bucket}
        assert module.exit_json.call_args[1]["changed"] is False

    @pytest.mark.parametrize("bucket, other", NAMESAKES)
    def test_create_ignores_the_rule_of_the_other_bucket(self, bucket, other):
        module = _module(_base_params(bucket=bucket, keep_previous_for="2d"))
        blade = _array({bucket: {}, other: {"rule1": _existing_rule()}})
        mock_post, dummy = _run(module, blade)

        blade.post_buckets_lifecycle_policies_rules.assert_called_once_with(
            bucket_names=[bucket], names=["rule1"], rule=mock_post.return_value
        )
        blade.patch_buckets_lifecycle_policies_rules.assert_not_called()
        assert _bucket_names_sent(blade) == {bucket}
        assert module.exit_json.call_args[1]["changed"] is True

    # ---------------- a fleet context ----------------

    def test_update_realm_rule_with_context(self):
        module = _module(
            _base_params(bucket=REALM_BUCKET, keep_previous_for="3d", context="peer1")
        )
        blade = _array({"bkt": {}, REALM_BUCKET: {"rule1": _existing_rule()}})
        dummy, mock_patch = _run(module, blade)

        blade.get_buckets.assert_called_once_with(
            names=[REALM_BUCKET], context_names=["peer1"]
        )
        blade.get_buckets_lifecycle_policies_rules.assert_called_once_with(
            bucket_names=[REALM_BUCKET], names=["rule1"], context_names=["peer1"]
        )
        mock_patch.assert_called_once_with(keep_previous_version_for=3 * DAY)
        blade.patch_buckets_lifecycle_policies_rules.assert_called_once_with(
            bucket_names=[REALM_BUCKET],
            names=["rule1"],
            rule=mock_patch.return_value,
            context_names=["peer1"],
        )
        assert module.exit_json.call_args[1]["changed"] is True

    def test_delete_realm_rule_with_context(self):
        module = _module(
            _base_params(bucket=REALM_BUCKET, state="absent", context="peer1")
        )
        blade = _array({"bkt": {}, REALM_BUCKET: {"rule1": _existing_rule()}})
        _run(module, blade)

        blade.get_buckets.assert_called_once_with(
            names=[REALM_BUCKET], context_names=["peer1"]
        )
        blade.delete_buckets_lifecycle_policies_rules.assert_called_once_with(
            bucket_names=[REALM_BUCKET], names=["rule1"], context_names=["peer1"]
        )
        assert module.exit_json.call_args[1]["changed"] is True

    def test_create_disabled_on_realm_bucket_with_context(self):
        module = _module(
            _base_params(
                bucket=REALM_BUCKET,
                keep_previous_for="2d",
                enabled=False,
                context="peer1",
            )
        )
        blade = _array({"bkt": {}, REALM_BUCKET: {}})
        mock_post, mock_patch = _run(module, blade)

        blade.post_buckets_lifecycle_policies_rules.assert_called_once_with(
            bucket_names=[REALM_BUCKET],
            names=["rule1"],
            rule=mock_post.return_value,
            context_names=["peer1"],
        )
        mock_patch.assert_called_once_with(enabled=False)
        blade.patch_buckets_lifecycle_policies_rules.assert_called_once_with(
            bucket_names=[REALM_BUCKET],
            names=["rule1"],
            rule=mock_patch.return_value,
            context_names=["peer1"],
        )
        assert module.exit_json.call_args[1]["changed"] is True

    @pytest.mark.parametrize("bucket", BOTH_BUCKETS)
    @pytest.mark.parametrize(
        "params, has_rule, method",
        [
            (
                {"keep_previous_for": "2d"},
                False,
                "post_buckets_lifecycle_policies_rules",
            ),
            (
                {"keep_previous_for": "3d"},
                True,
                "patch_buckets_lifecycle_policies_rules",
            ),
            ({"state": "absent"}, True, "delete_buckets_lifecycle_policies_rules"),
        ],
    )
    def test_fleet_member_names_itself_as_context(
        self, bucket, params, has_rule, method
    ):
        # no context in the task: a fleet member sends its own name, for a bucket
        # in a realm exactly as for any other bucket
        module = _module(_base_params(bucket=bucket, **params))
        rules = {"rule1": _existing_rule()} if has_rule else {}
        blade = _array({"bkt": dict(rules), REALM_BUCKET: dict(rules)})
        blade.get_fleets.return_value = _response(200, [Mock()])
        local_array = Mock()
        local_array.name = "local-fb"
        blade.get_arrays.return_value.status_code = 200
        blade.get_arrays.return_value.items = [local_array]
        _run(module, blade)

        blade.get_buckets.assert_called_once_with(
            names=[bucket], context_names=["local-fb"]
        )
        blade.get_buckets_lifecycle_policies_rules.assert_called_once_with(
            bucket_names=[bucket], names=["rule1"], context_names=["local-fb"]
        )
        write = getattr(blade, method)
        write.assert_called_once()
        assert write.call_args[1]["bucket_names"] == [bucket]
        assert write.call_args[1]["context_names"] == ["local-fb"]
        assert _bucket_names_sent(blade) == {bucket}
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    # ---------------- refusals ----------------

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_bare_name_of_a_bucket_in_a_realm_fails(self, check_mode):
        module = _module(
            _base_params(bucket="bkt", keep_previous_for="2d"),
            check_mode=check_mode,
        )
        blade = _array({REALM_BUCKET: {"rule1": _existing_rule()}})
        _run(module, blade)

        module.fail_json.assert_called_once_with(
            msg="Specified bucket bkt does not exist"
        )
        module.exit_json.assert_not_called()
        blade.get_buckets.assert_called_once_with(names=["bkt"])
        blade.get_buckets_lifecycle_policies_rules.assert_not_called()
        assert _no_rule_written(blade)

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_bare_name_of_a_bucket_in_a_realm_has_no_rule_to_delete(self, check_mode):
        # the bucket of that name outside any realm does not exist, so its
        # rule is absent; the rule of the bucket in the realm is left alone
        module = _module(
            _base_params(bucket="bkt", state="absent"), check_mode=check_mode
        )
        blade = _array({REALM_BUCKET: {"rule1": _existing_rule()}})
        _run(module, blade)

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(
            changed=False, msg=_no_bucket("bkt", "rule1")
        )
        module.warn.assert_not_called()
        blade.get_buckets.assert_called_once_with(names=["bkt"])
        blade.get_realms.assert_not_called()
        blade.get_buckets_lifecycle_policies_rules.assert_not_called()
        assert _no_rule_written(blade)

    @pytest.mark.parametrize("bucket", BOTH_BUCKETS)
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_abort_on_a_tagged_rule_fails_and_names_the_bucket(
        self, bucket, check_mode
    ):
        module = _module(
            _base_params(bucket=bucket, abort_uploads_after="1d"),
            check_mode=check_mode,
        )
        blade = _array(
            {
                "bkt": {"rule1": _existing_rule(tags=[_tag("env", "dev")])},
                REALM_BUCKET: {"rule1": _existing_rule(tags=[_tag("env", "dev")])},
            }
        )
        _run(module, blade)

        module.fail_json.assert_called_once()
        assert (
            "lifecycle rule rule1 for bucket {0} while the rule has tags".format(bucket)
            in module.fail_json.call_args[1]["msg"]
        )
        module.exit_json.assert_not_called()
        assert _no_rule_written(blade)
        assert _bucket_names_sent(blade) == {bucket}

    @pytest.mark.parametrize("bucket, other", NAMESAKES)
    def test_abort_is_judged_by_the_rule_of_the_named_bucket_alone(self, bucket, other):
        module = _module(_base_params(bucket=bucket, abort_uploads_after="1d"))
        blade = _array(
            {
                bucket: {"rule1": _existing_rule()},
                other: {"rule1": _existing_rule(tags=[_tag("env", "dev")])},
            }
        )
        dummy, mock_patch = _run(module, blade)

        module.fail_json.assert_not_called()
        mock_patch.assert_called_once_with(abort_incomplete_multipart_uploads_after=DAY)
        blade.patch_buckets_lifecycle_policies_rules.assert_called_once_with(
            bucket_names=[bucket], names=["rule1"], rule=mock_patch.return_value
        )
        assert _bucket_names_sent(blade) == {bucket}
        assert module.exit_json.call_args[1]["changed"] is True

    @pytest.mark.parametrize("bucket", ["zznorealm::bkt", "realm1::other"])
    def test_realm_qualified_name_the_array_does_not_hold_fails(self, bucket):
        module = _module(_base_params(bucket=bucket, keep_previous_for="2d"))
        blade = _array({"bkt": {}, REALM_BUCKET: {}})
        _run(module, blade)

        module.fail_json.assert_called_once_with(
            msg="Specified bucket {0} does not exist".format(bucket)
        )
        blade.get_buckets.assert_called_once_with(names=[bucket])
        blade.get_buckets_lifecycle_policies_rules.assert_not_called()
        assert _no_rule_written(blade)

    @pytest.mark.parametrize(
        "method, params, has_rule, message",
        [
            (
                "get_buckets_lifecycle_policies_rules",
                {"keep_previous_for": "2d"},
                False,
                "Failed to read lifecycle rule rule1 for bucket realm1::bkt.",
            ),
            (
                "post_buckets_lifecycle_policies_rules",
                {"keep_previous_for": "2d"},
                False,
                "Failed to create lifecycle rule rule1 for bucket realm1::bkt.",
            ),
            (
                "patch_buckets_lifecycle_policies_rules",
                {"enabled": False},
                True,
                "Failed to update lifecycle rule rule1 for bucket realm1::bkt.",
            ),
            (
                "delete_buckets_lifecycle_policies_rules",
                {"state": "absent"},
                True,
                "Failed to delete lifecycle rule rule1 for bucket realm1::bkt.",
            ),
        ],
    )
    def test_api_errors_name_the_realm_bucket(self, method, params, has_rule, message):
        module = _module(_base_params(bucket=REALM_BUCKET, **params))
        rules = {"rule1": _existing_rule()} if has_rule else {}
        blade = _array({REALM_BUCKET: rules})
        setattr(blade, method, Mock(return_value=_response(400)))
        _run(module, blade)

        module.fail_json.assert_called_once()
        assert module.fail_json.call_args[1]["msg"].startswith(message)
        module.exit_json.assert_not_called()


def _no_bucket(bucket, name):
    return (
        "The array reports that bucket {0} does not exist, so lifecycle rule "
        "{1} is taken as absent.".format(bucket, name)
    )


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


def _rules(*names):
    """The rules of a bucket, by name"""
    return dict((name, _existing_rule(name=name)) for name in names)


def _two_buckets():
    """Two buckets at array level and one in a realm, each with rules.

    logs* matches the bucket logs alone, and both logs and realm1::bkt hold
    two rules whose names differ by letter case alone.
    """
    return {
        "logs": _rules("RULE1", "rule1", "rule2"),
        "bkt": _rules("rule1"),
        REALM_BUCKET: _rules("RULE1", "rule1"),
    }


def _rule_names(buckets):
    return dict((bucket, sorted(rules)) for bucket, rules in buckets.items())


class TestAbsentNames:
    """state=absent for a name that no bucket and no rule has changes nothing.

    Such a rule is not there. That is settled from the task alone, before
    the array is contacted, and nothing is deleted: not the rule of a bucket
    that a pattern matches, which the array would delete.
    """

    @staticmethod
    def _unchanged(module, blade, warning, buckets, before=None):
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once_with(warning)
        # decided from the task: no login, and the array is not even asked
        module.login.assert_not_called()
        assert blade.mock_calls == []
        assert _rule_names(buckets) == (before or _rule_names(_two_buckets()))

    def test_module_runs_with_the_name_helpers_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        for helper in ("absent_unless_one_object_name", "one_object_name"):
            assert getattr(sys.modules[MOD], helper) is getattr(real_common, helper)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "bucket,why",
        [
            ("logs*", "pattern"),
            ("log*", "pattern"),
            ("*", "pattern"),
            ("realm1::*", "pattern"),
            ("zz*", "pattern"),
            ("logs,bkt", "pattern"),
            ("logs,", "pattern"),
            (",logs", "pattern"),
            ("", "empty"),
            ("  ", "empty"),
            ("logs\nbkt", "control"),
        ],
    )
    def test_name_of_no_bucket_ends_the_removal_unchanged(
        self, bucket, why, check_mode
    ):
        buckets = _two_buckets()
        blade = _array(buckets)
        module = _module(
            _base_params(bucket=bucket, state="absent"), check_mode=check_mode
        )
        _run(module, blade)
        self._unchanged(module, blade, _no_name("bucket", bucket, why), buckets)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "name,why",
        [
            ("rule1,rule2", "pattern"),
            ("rule1,", "pattern"),
            (",rule1", "pattern"),
            ("rule*,", "pattern"),
            ("rule*,rule1", "pattern"),
            ("", "empty"),
            ("  ", "empty"),
            ("rule1\nrule2", "control"),
        ],
    )
    def test_name_of_no_rule_ends_the_removal_unchanged(self, name, why, check_mode):
        # "rule*," is read as the rule named rule*, which the bucket holds
        buckets = _two_buckets()
        buckets["logs"].update(_rules("rule*"))
        before = _rule_names(buckets)
        blade = _array(buckets)
        module = _module(
            _base_params(bucket="logs", name=name, state="absent"),
            check_mode=check_mode,
        )
        _run(module, blade)
        self._unchanged(module, blade, _no_name("name", name, why), buckets, before)

    @pytest.mark.parametrize("check_mode", [False, True])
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
        buckets = _two_buckets()
        blade = _array(buckets)
        module = _module(
            _base_params(bucket=bucket, state="absent"), check_mode=check_mode
        )
        _run(module, blade)
        self._unchanged(module, blade, _no_name(option, value, "empty"), buckets)

    def test_bucket_is_judged_before_the_rule(self):
        buckets = _two_buckets()
        blade = _array(buckets)
        module = _module(_base_params(bucket="logs*", name="rule1,", state="absent"))
        _run(module, blade)
        self._unchanged(module, blade, _no_name("bucket", "logs*"), buckets)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "params,message",
        [
            ({"bucket": "logs*"}, ONE_BUCKET.format("logs*")),
            ({"bucket": "log*"}, ONE_BUCKET.format("log*")),
            ({"bucket": "zz*"}, ONE_BUCKET.format("zz*")),
            ({"bucket": "logs,"}, ONE_BUCKET.format("logs,")),
            ({"bucket": ",logs"}, ONE_BUCKET.format(",logs")),
            ({"bucket": "logs,bkt"}, ONE_BUCKET.format("logs,bkt")),
            ({"name": "rule1,"}, ONE_RULE.format("rule1,")),
            ({"name": ",rule1"}, ONE_RULE.format(",rule1")),
            ({"name": "rule8,rule9"}, ONE_RULE.format("rule8,rule9")),
        ],
    )
    def test_only_a_removing_task_is_settled_by_its_names(
        self, params, message, check_mode
    ):
        # logs* and "logs," are read as the bucket logs, "rule1," as its rule
        # rule1, and a request that writes acts on what they are read as
        buckets = _two_buckets()
        blade = _array(buckets)
        module = _module(
            _base_params(keep_previous_for="9d", **params), check_mode=check_mode
        )
        _run(module, blade)
        # state=present is refused, from the task alone
        module.fail_json.assert_called_once_with(msg=message)
        module.exit_json.assert_not_called()
        module.warn.assert_not_called()
        module.login.assert_not_called()
        assert blade.mock_calls == []
        assert _rule_names(buckets) == _rule_names(_two_buckets())


class TestAbsentRule:
    """state=absent deletes the rule the task names, and that rule alone"""

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "bucket,stored",
        [("logs", "logs"), (" LOGS ", "logs"), ("Realm1::Bkt", REALM_BUCKET)],
    )
    @pytest.mark.parametrize(
        "name,rule", [("rule1", "rule1"), ("RULE1", "RULE1"), (" rule1 ", "rule1")]
    )
    def test_rule_is_deleted_under_the_names_the_array_returned(
        self, name, rule, bucket, stored, check_mode
    ):
        # the read answers with RULE1 first and then rule1, whichever is asked for
        buckets = _two_buckets()
        blade = _array(buckets)
        params = _base_params(bucket=bucket, name=name, state="absent")
        module = _module(params, check_mode=check_mode)
        _run(module, blade)

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        module.warn.assert_not_called()
        expected = _rule_names(_two_buckets())
        if check_mode:
            assert _no_rule_written(blade)
            assert _rule_names(buckets) == expected
            return
        blade.delete_buckets_lifecycle_policies_rules.assert_called_once_with(
            bucket_names=[stored], names=[rule]
        )
        expected[stored].remove(rule)
        assert _rule_names(buckets) == expected
        again = _module(dict(params))
        _run(again, blade)
        again.exit_json.assert_called_once_with(changed=False)
        assert _rule_names(buckets) == expected

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("name", ["Rule1", "rULE1", "RULE2", "rule9"])
    def test_rule_of_another_spelling_is_another_rule(self, name, check_mode):
        # the array answers the read with the rules that differ by letter case
        buckets = _two_buckets()
        blade = _array(buckets)
        module = _module(
            _base_params(bucket="logs", name=name, state="absent"),
            check_mode=check_mode,
        )
        _run(module, blade)

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_not_called()
        assert _no_rule_written(blade)
        assert _rule_names(buckets) == _rule_names(_two_buckets())

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("name", ["rule*", " rule* "])
    def test_rule_whose_name_holds_an_asterisk_is_deleted_and_no_other(
        self, name, check_mode
    ):
        # a * in the name of a rule is a character of it, not a pattern
        buckets = _two_buckets()
        buckets["logs"].update(_rules("rule*"))
        blade = _array(buckets)
        params = _base_params(bucket="logs", name=name, state="absent")
        module = _module(params, check_mode=check_mode)
        _run(module, blade)

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        module.warn.assert_not_called()
        if check_mode:
            assert _no_rule_written(blade)
            assert sorted(buckets["logs"]) == ["RULE1", "rule*", "rule1", "rule2"]
            return
        blade.delete_buckets_lifecycle_policies_rules.assert_called_once_with(
            bucket_names=["logs"], names=["rule*"]
        )
        assert sorted(buckets["logs"]) == ["RULE1", "rule1", "rule2"]
        again = _module(dict(params))
        _run(again, blade)
        again.exit_json.assert_called_once_with(changed=False)
        again.warn.assert_not_called()
        assert sorted(buckets["logs"]) == ["RULE1", "rule1", "rule2"]

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("name", ["rule*", "RULE*", "*", "r*1"])
    def test_asterisk_in_a_rule_name_matches_no_other_rule(self, name, check_mode):
        buckets = _two_buckets()
        blade = _array(buckets)
        module = _module(
            _base_params(bucket="logs", name=name, state="absent"),
            check_mode=check_mode,
        )
        _run(module, blade)

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_not_called()
        blade.get_buckets_lifecycle_policies_rules.assert_called_once_with(
            bucket_names=["logs"], names=[name]
        )
        assert _no_rule_written(blade)
        assert _rule_names(buckets) == _rule_names(_two_buckets())

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_state_present_takes_an_asterisk_in_a_rule_name_as_it_did(self, check_mode):
        buckets = _two_buckets()
        blade = _array(buckets)
        module = _module(
            _base_params(bucket="logs", name="rule*", keep_previous_for="2d"),
            check_mode=check_mode,
        )
        _run(module, blade)

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        if check_mode:
            assert _no_rule_written(blade)
            return
        assert blade.post_buckets_lifecycle_policies_rules.call_count == 1
        sent = blade.post_buckets_lifecycle_policies_rules.call_args[1]
        assert (sent["bucket_names"], sent["names"]) == (["logs"], ["rule*"])

    def test_refused_read_of_the_rule_is_not_a_missing_rule(self):
        buckets = _two_buckets()
        blade = _array(buckets)
        blade.get_buckets_lifecycle_policies_rules = Mock(
            return_value=_response(403, message=REFUSED)
        )
        module = _module(_base_params(bucket="logs", state="absent"))
        _run(module, blade)

        module.fail_json.assert_called_once_with(
            msg="Failed to read lifecycle rule rule1 for bucket logs. Error: " + REFUSED
        )
        module.exit_json.assert_not_called()
        assert _no_rule_written(blade)

    def test_context_is_sent_with_every_request(self):
        buckets = _two_buckets()
        blade = _array(buckets)
        module = _module(_base_params(bucket="LOGS", state="absent", context="peer1"))
        _run(module, blade)

        blade.get_buckets.assert_called_once_with(
            names=["LOGS"], context_names=["peer1"]
        )
        blade.get_buckets_lifecycle_policies_rules.assert_called_once_with(
            bucket_names=["logs"], names=["rule1"], context_names=["peer1"]
        )
        blade.delete_buckets_lifecycle_policies_rules.assert_called_once_with(
            bucket_names=["logs"], names=["rule1"], context_names=["peer1"]
        )
        module.exit_json.assert_called_once_with(changed=True)


# option values that state=present refuses, and a date in the past, which it
# warns about
BAD_SETTINGS = [
    {"keep_previous_for": "5h"},
    {"keep_current_for": "x"},
    {"abort_uploads_after": "1m"},
    {"keep_previous_for": "1d", "keep_previous_versions_count": 500},
    {"prefix": "p" * 1025},
    {"tags": [{"key": "env", "value": "a"}, {"key": "env", "value": "b"}]},
    {"tags": [{"key": "k%d" % i, "value": "v"} for i in range(11)]},
    {"tags": [{"key": "env", "value": "dev"}], "abort_uploads_after": "1d"},
    {"tags": [{"key": "env", "value": "dev"}], "abort_uploads_after": "xd"},
    {"keep_current_until": "not-a-date"},
    {"keep_current_until": "2001-01-01"},
]


class TestAbsentIgnoresSettings:
    """state=absent does not use the settings of a rule and does not check them"""

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("settings", BAD_SETTINGS)
    def test_rule_is_deleted_whatever_the_settings_hold(self, settings, check_mode):
        buckets = _two_buckets()
        blade = _array(buckets)
        module = _module(
            _base_params(bucket="bkt", state="absent", **settings),
            check_mode=check_mode,
        )
        _run(module, blade)

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        module.warn.assert_not_called()
        assert _rule_names(buckets)["bkt"] == (["rule1"] if check_mode else [])

    @pytest.mark.parametrize("settings", BAD_SETTINGS)
    @pytest.mark.parametrize(
        "bucket,name,msg",
        [("bkt", "rule9", None), ("nope", "rule1", _no_bucket("nope", "rule1"))],
    )
    def test_missing_rule_and_missing_bucket_are_unchanged(
        self, bucket, name, msg, settings
    ):
        buckets = _two_buckets()
        blade = _array(buckets)
        module = _module(
            _base_params(bucket=bucket, name=name, state="absent", **settings)
        )
        _run(module, blade)

        module.fail_json.assert_not_called()
        if msg:
            module.exit_json.assert_called_once_with(changed=False, msg=msg)
        else:
            module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_not_called()
        assert _no_rule_written(blade)

    @pytest.mark.parametrize("settings", BAD_SETTINGS[:10])
    def test_same_settings_are_still_refused_for_state_present(self, settings):
        buckets = _two_buckets()
        blade = _array(buckets)
        module = _module(_base_params(bucket="bkt", **settings))
        _run(module, blade)

        module.fail_json.assert_called_once()
        module.exit_json.assert_not_called()
        assert _no_rule_written(blade)


class TestAbsentWithoutBucket:
    """state=absent changes nothing when the array says the bucket does not exist"""

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "bucket,realm",
        [
            ("nope", None),
            ("NOPE", None),
            (" nope ", None),
            ("realm1::nope", "realm1"),
            ("REALM1::Nope", "REALM1"),
            ("zznorealm::bkt", "zznorealm"),
            ("realm3::bkt", "realm3"),
        ],
    )
    def test_missing_bucket_is_no_change(self, bucket, realm, check_mode):
        """At array level, in a realm, in a realm that does not exist and in
        a realm without a bucket
        """
        buckets = _two_buckets()
        blade = _array(buckets, realms=("realm3",))
        module = _module(
            _base_params(bucket=bucket, state="absent"), check_mode=check_mode
        )
        _run(module, blade)

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(
            changed=False, msg=_no_bucket(bucket, "rule1")
        )
        module.warn.assert_not_called()
        blade.get_buckets.assert_called_once_with(names=[bucket])
        if realm:
            blade.get_realms.assert_called_once_with(names=[realm])
        else:
            blade.get_realms.assert_not_called()
        blade.get_buckets_lifecycle_policies_rules.assert_not_called()
        assert _no_rule_written(blade)
        assert _rule_names(buckets) == _rule_names(_two_buckets())

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_present_still_fails(self, check_mode):
        blade = _array(_two_buckets())
        module = _module(
            _base_params(bucket="realm1::nope", keep_previous_for="2d"),
            check_mode=check_mode,
        )
        _run(module, blade)

        module.fail_json.assert_called_once_with(
            msg="Specified bucket realm1::nope does not exist"
        )
        blade.get_realms.assert_not_called()
        assert _no_rule_written(blade)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("bucket", [REALM_BUCKET, "realm1::nope", "realm3::bkt"])
    def test_realm_that_is_not_shown_fails(self, bucket, check_mode):
        """A bucket of a realm outside the scope of the identity is answered
        like a missing one, so its rule is not taken as absent
        """
        buckets = _two_buckets()
        blade = _array(buckets, scope="realm2", realms=("realm2", "realm3"))
        module = _module(
            _base_params(bucket=bucket, state="absent"), check_mode=check_mode
        )
        _run(module, blade)

        realm = bucket.split("::")[0]
        module.fail_json.assert_called_once_with(
            msg="Bucket {0} cannot be looked up: realm {1} is not shown to the "
            "identity of this task.".format(bucket, realm)
        )
        module.exit_json.assert_not_called()
        blade.get_realms.assert_called_once_with(names=[realm])
        assert _no_rule_written(blade)
        assert _rule_names(buckets) == _rule_names(_two_buckets())

    def test_realm_administrator_deletes_the_rule_of_its_realm(self):
        buckets = _two_buckets()
        blade = _array(buckets, scope="realm1")
        module = _module(_base_params(bucket=REALM_BUCKET, state="absent"))
        _run(module, blade)

        module.exit_json.assert_called_once_with(changed=True)
        blade.get_realms.assert_not_called()
        assert _rule_names(buckets)[REALM_BUCKET] == ["RULE1"]

    def test_context_is_sent_with_the_realm_read(self):
        blade = _array(_two_buckets())
        module = _module(
            _base_params(bucket="realm1::nope", state="absent", context="peer1")
        )
        _run(module, blade)

        blade.get_realms.assert_called_once_with(
            names=["realm1"], context_names=["peer1"]
        )
        module.exit_json.assert_called_once_with(
            changed=False, msg=_no_bucket("realm1::nope", "rule1")
        )

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_refused_read_of_the_realm_fails(self, check_mode):
        blade = _array(_two_buckets())
        blade.get_realms = Mock(return_value=_response(403, message=REFUSED))
        module = _module(
            _base_params(bucket="realm1::nope", state="absent"), check_mode=check_mode
        )
        _run(module, blade)

        module.fail_json.assert_called_once_with(
            msg="Failed to read realm realm1. Error: " + REFUSED
        )
        module.exit_json.assert_not_called()


class TestBucketRead:
    """A read of the bucket that the array refuses is not a missing bucket"""

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("state", ["present", "absent"])
    @pytest.mark.parametrize("message", [REFUSED, NO_NAME, "Internal error."])
    def test_refused_read_fails_with_the_message_of_the_array(
        self, message, state, check_mode
    ):
        buckets = _two_buckets()
        blade = _array(buckets)
        blade.get_buckets = Mock(return_value=_response(400, message=message))
        module = _module(
            _base_params(bucket="logs", state=state, keep_previous_for="2d"),
            check_mode=check_mode,
        )
        _run(module, blade)

        module.fail_json.assert_called_once_with(
            msg="Failed to read bucket logs. Error: " + message
        )
        module.exit_json.assert_not_called()
        blade.get_buckets_lifecycle_policies_rules.assert_not_called()
        assert _no_rule_written(blade)

    @pytest.mark.parametrize("state", ["present", "absent"])
    def test_refusal_without_a_message_is_not_a_missing_bucket(self, state):
        blade = _array(_two_buckets())
        blade.get_buckets = Mock(return_value=_response(403))
        module = _module(
            _base_params(bucket="logs", state=state, keep_previous_for="2d")
        )
        _run(module, blade)

        module.fail_json.assert_called_once_with(
            msg="Failed to read bucket logs. Error: Unknown error"
        )

    def test_pattern_is_not_read_for_state_present(self):
        blade = _array(_two_buckets())
        module = _module(_base_params(bucket="zz*", keep_previous_for="2d"))
        _run(module, blade)

        module.fail_json.assert_called_once_with(msg=ONE_BUCKET.format("zz*"))
        blade.get_buckets.assert_not_called()

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("state", ["present", "absent"])
    @pytest.mark.parametrize("bucket", ["logs", "nope", REALM_BUCKET])
    def test_context_that_is_not_in_the_fleet_fails_as_that(
        self, bucket, state, check_mode
    ):
        buckets = _two_buckets()
        blade = _array(buckets)
        blade.get_buckets = Mock(return_value=_response(400, message=NOT_IN_FLEET))
        module = _module(
            _base_params(
                bucket=bucket, state=state, keep_previous_for="2d", context="Array9"
            ),
            check_mode=check_mode,
        )
        _run(module, blade)

        module.fail_json.assert_called_once_with(
            msg="Array Array9 named in context is not in the fleet. Error: Cannot "
            "find array in fleet"
        )
        module.exit_json.assert_not_called()
        blade.get_buckets.assert_called_once_with(
            names=[bucket], context_names=["Array9"]
        )
        blade.get_realms.assert_not_called()
        assert _no_rule_written(blade)
        assert _rule_names(buckets) == _rule_names(_two_buckets())

    @pytest.mark.parametrize("state", ["present", "absent"])
    def test_task_without_a_context_keeps_the_message_of_the_array(self, state):
        blade = _array(_two_buckets())
        blade.get_buckets = Mock(return_value=_response(400, message=NOT_IN_FLEET))
        module = _module(
            _base_params(bucket="logs", state=state, keep_previous_for="2d")
        )
        _run(module, blade)

        module.fail_json.assert_called_once_with(
            msg="Failed to read bucket logs. Error: Cannot find array in fleet"
        )


class TestContextOnEveryRequest:
    """With a context every request of a task carries it, a read as a write.

    A request without it goes to the array that receives the request, so a
    rule read on the fleet member the task names is changed or deleted
    there and nowhere else. Without a context no request carries one.
    """

    # (the task, the number of requests that change the array)
    TASKS = [
        ({"name": "rule9", "keep_previous_for": "2d"}, 1),
        ({"name": "rule9", "keep_previous_for": "2d", "enabled": False}, 2),
        ({"name": "rule9", "keep_current_until": "2030-01-01"}, 1),
        ({"name": "rule2", "keep_previous_for": "9d", "prefix": "tmp/"}, 1),
        ({"name": "rule2", "keep_current_until": "2030-01-01"}, 1),
        ({"state": "absent"}, 1),
        ({"state": "absent", "bucket": "realm1::nope"}, 0),
    ]

    @staticmethod
    def _run(task, context, fleet=None):
        blade = _array(_two_buckets())
        if fleet:
            blade.get_fleets.return_value = _response(200, [Mock()])
            local_array = Mock()
            local_array.name = fleet
            blade.get_arrays.return_value.status_code = 200
            blade.get_arrays.return_value.items = [local_array]
        params = _base_params(bucket="logs", context=context)
        params.update(task)
        module = _module(params)
        _run(module, blade)
        module.fail_json.assert_not_called()
        return blade

    @staticmethod
    def _contexts(blade):
        """The context of every request the module sent, reads and writes"""
        sent = []
        for method in (
            blade.get_buckets,
            blade.get_realms,
            blade.get_buckets_lifecycle_policies_rules,
            blade.post_buckets_lifecycle_policies_rules,
            blade.patch_buckets_lifecycle_policies_rules,
            blade.delete_buckets_lifecycle_policies_rules,
        ):
            sent.extend(call[1].get("context_names") for call in method.call_args_list)
        return sent

    @staticmethod
    def _writes(blade):
        return (
            blade.post_buckets_lifecycle_policies_rules.call_count
            + blade.patch_buckets_lifecycle_policies_rules.call_count
            + blade.delete_buckets_lifecycle_policies_rules.call_count
        )

    @pytest.mark.parametrize("task,writes", TASKS)
    def test_every_request_carries_the_context_of_the_task(self, task, writes):
        blade = self._run(task, "peer1")
        assert self._writes(blade) == writes
        sent = self._contexts(blade)
        # the reads of the bucket and of the rule, or of the realm, and the writes
        assert len(sent) == writes + 2
        assert sent == [["peer1"]] * len(sent)

    @pytest.mark.parametrize("task,writes", TASKS)
    def test_fleet_member_sends_its_own_name_with_every_request(self, task, writes):
        blade = self._run(task, "", fleet="local-fb")
        assert self._writes(blade) == writes
        assert self._contexts(blade) == [["local-fb"]] * (writes + 2)

    @pytest.mark.parametrize("task,writes", TASKS)
    def test_no_request_carries_a_context_without_one(self, task, writes):
        blade = self._run(task, "")
        assert self._writes(blade) == writes
        assert self._contexts(blade) == [None] * (writes + 2)


def _rules_that_differ():
    """The buckets of _two_buckets(), where rule1 keeps previous versions for
    five days and RULE1, like every other rule, for two.
    """
    buckets = _two_buckets()
    for bucket in ("logs", REALM_BUCKET):
        buckets[bucket]["rule1"] = _existing_rule(
            name="rule1", keep_previous_version_for=5 * DAY
        )
    return buckets


class TestPresentRuleBySpelling:
    """state=present compares and changes the rule the task spells.

    The array answers the read of a rule name with every rule of the bucket
    whose name differs from it by letter case alone, the upper case one
    first. The rule of the task is the one spelled as the task spells it.
    When the bucket holds the name in other spellings only, the first rule
    of the answer is taken, as it always was, and no rule is created.
    """

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("bucket", ["logs", REALM_BUCKET])
    @pytest.mark.parametrize("name,days", [("rule1", 5), ("RULE1", 2)])
    def test_rule_that_is_in_line_is_unchanged(self, name, days, bucket, check_mode):
        blade = _array(_rules_that_differ())
        module = _module(
            _base_params(
                bucket=bucket, name=name, keep_previous_for="{0}d".format(days)
            ),
            check_mode=check_mode,
        )
        _run(module, blade)

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        assert _no_rule_written(blade)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("bucket", ["logs", REALM_BUCKET])
    @pytest.mark.parametrize("name,days", [("rule1", 2), ("RULE1", 5)])
    def test_rule_that_differs_is_changed(self, name, days, bucket, check_mode):
        # the other rule of the pair has the value the task asks for
        blade = _array(_rules_that_differ())
        module = _module(
            _base_params(
                bucket=bucket, name=name, keep_previous_for="{0}d".format(days)
            ),
            check_mode=check_mode,
        )
        _post, mock_patch = _run(module, blade)

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        if check_mode:
            assert _no_rule_written(blade)
            return
        blade.post_buckets_lifecycle_policies_rules.assert_not_called()
        blade.patch_buckets_lifecycle_policies_rules.assert_called_once()
        sent = blade.patch_buckets_lifecycle_policies_rules.call_args[1]
        assert (sent["bucket_names"], sent["names"]) == ([bucket], [name])
        mock_patch.assert_called_once_with(keep_previous_version_for=days * DAY)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("name", ["Rule1", "rULE1"])
    def test_spelling_the_bucket_does_not_hold_is_in_line_with_the_first_rule(
        self, name, check_mode
    ):
        # the read answers with RULE1 and rule1; neither is spelled as the
        # task spells it, so the first is compared, as before
        blade = _array(_rules_that_differ())
        module = _module(
            _base_params(bucket="logs", name=name, keep_previous_for="2d"),
            check_mode=check_mode,
        )
        _run(module, blade)

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        assert _no_rule_written(blade)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "settings,sent",
        [
            ({"keep_previous_for": "9d"}, {"keep_previous_version_for": 9 * DAY}),
            ({"enabled": False}, {"enabled": False}),
        ],
    )
    def test_spelling_the_bucket_does_not_hold_never_creates_a_second_rule(
        self, settings, sent, check_mode
    ):
        # a change is sent under the name of the task, as before, for the
        # array to answer: it changes a rule under its stored spelling only
        blade = _array(_rules_that_differ())
        module = _module(
            _base_params(bucket="logs", name="Rule1", **settings),
            check_mode=check_mode,
        )
        _post, mock_patch = _run(module, blade)

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        blade.post_buckets_lifecycle_policies_rules.assert_not_called()
        if check_mode:
            assert _no_rule_written(blade)
            return
        blade.patch_buckets_lifecycle_policies_rules.assert_called_once()
        request = blade.patch_buckets_lifecycle_policies_rules.call_args[1]
        assert (request["bucket_names"], request["names"]) == (["logs"], ["Rule1"])
        mock_patch.assert_called_once_with(**sent)

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_only_rule_of_another_spelling_is_still_taken(self, check_mode):
        # the read answers with Solo, and the task is in line with it
        buckets = {"logs": _rules("Solo")}
        blade = _array(buckets)
        module = _module(
            _base_params(
                bucket="logs",
                name="solo",
                prefix="logs/",
                keep_previous_for="2d",
                keep_previous_versions_count=3,
            ),
            check_mode=check_mode,
        )
        _run(module, blade)

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        assert _no_rule_written(blade)
        assert list(buckets["logs"]) == ["Solo"]

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_name_in_no_spelling_of_the_bucket_is_created(self, check_mode):
        blade = _array(_rules_that_differ())
        module = _module(
            _base_params(bucket="logs", name="rule7", keep_previous_for="2d"),
            check_mode=check_mode,
        )
        mock_post, _patch = _run(module, blade)

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        blade.patch_buckets_lifecycle_policies_rules.assert_not_called()
        if check_mode:
            assert _no_rule_written(blade)
            return
        blade.post_buckets_lifecycle_policies_rules.assert_called_once()
        request = blade.post_buckets_lifecycle_policies_rules.call_args[1]
        assert (request["bucket_names"], request["names"]) == (["logs"], ["rule7"])
        mock_post.assert_called_once_with(keep_previous_version_for=2 * DAY)

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_blanks_around_the_name_are_not_part_of_it(self, check_mode):
        blade = _array(_rules_that_differ())
        module = _module(
            _base_params(bucket="logs", name=" rule1 ", keep_previous_for="5d"),
            check_mode=check_mode,
        )
        _run(module, blade)

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        assert _no_rule_written(blade)

    def test_name_with_blanks_is_sent_as_it_is_given(self):
        blade = _array(_rules_that_differ())
        module = _module(
            _base_params(bucket="logs", name=" rule1 ", keep_previous_for="2d")
        )
        _run(module, blade)

        module.exit_json.assert_called_once_with(changed=True)
        blade.get_buckets_lifecycle_policies_rules.assert_called_once_with(
            bucket_names=["logs"], names=[" rule1 "]
        )
        sent = blade.patch_buckets_lifecycle_policies_rules.call_args[1]
        assert (sent["bucket_names"], sent["names"]) == (["logs"], [" rule1 "])

    def test_get_rule_takes_the_rule_of_the_spelling(self):
        buckets = _rules_that_differ()
        blade = _array(buckets)
        for name in ("rule1", "RULE1", " rule1 "):
            module = _module(_base_params(bucket="logs", name=name))
            assert _get_rule(module, blade) is buckets["logs"][name.strip()]
        # no rule is spelled that way: the first of the answer, as before
        module = _module(_base_params(bucket="logs", name="Rule1"))
        assert _get_rule(module, blade) is buckets["logs"]["RULE1"]
        module = _module(_base_params(bucket="logs", name="rule7"))
        assert _get_rule(module, blade) is None


NOT_A_NUMBER = (
    "'{0}' format incorrect - specify a whole number of days or weeks, for "
    "example 30d or 2w"
)
NO_UNIT = "'{0}' format incorrect - specify as 'd' or 'w'"
DURATION_OPTIONS = ["keep_previous_for", "keep_current_for", "abort_uploads_after"]
# text that is no duration, and what the task says of it
NO_DURATIONS = [
    ("xd", NOT_A_NUMBER),
    ("1.5d", NOT_A_NUMBER),
    ("d", NOT_A_NUMBER),
    ("w", NOT_A_NUMBER),
    ("-1d", NOT_A_NUMBER),
    ("1e3w", NOT_A_NUMBER),
    ("two w", NOT_A_NUMBER),
    ("", NO_UNIT),
    ("10", NO_UNIT),
    ("3h", NO_UNIT),
    ("x", NO_UNIT),
    ("2d ", NO_UNIT),
]


class TestDurations:
    """A duration that is no whole number of days or weeks fails the task.

    That is decided from the task alone, before the array is contacted, so
    check mode and a real run agree.
    """

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("option", DURATION_OPTIONS)
    @pytest.mark.parametrize("value,message", NO_DURATIONS)
    @pytest.mark.parametrize("name", ["rule1", "rule9"])
    def test_text_that_is_no_duration_fails_before_the_array(
        self, name, value, message, option, check_mode
    ):
        buckets = _two_buckets()
        blade = _array(buckets)
        params = _base_params(bucket="logs", name=name)
        params[option] = value
        module = _module(params, check_mode=check_mode)
        _run(module, blade)

        module.fail_json.assert_called_once_with(msg=message.format(option))
        module.exit_json.assert_not_called()
        module.login.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_abort_with_tags_that_is_no_duration_fails_the_same_way(self, check_mode):
        blade = _array(_two_buckets())
        module = _module(
            _base_params(
                bucket="logs",
                tags=[{"key": "env", "value": "dev"}],
                abort_uploads_after="xd",
            ),
            check_mode=check_mode,
        )
        _run(module, blade)

        module.fail_json.assert_called_once_with(
            msg=NOT_A_NUMBER.format("abort_uploads_after")
        )
        module.login.assert_not_called()

    def test_first_of_several_is_named(self):
        blade = _array(_two_buckets())
        module = _module(
            _base_params(
                bucket="logs", keep_previous_for="xd", abort_uploads_after="yd"
            )
        )
        _run(module, blade)
        module.fail_json.assert_called_once_with(
            msg=NOT_A_NUMBER.format("keep_previous_for")
        )

    def test_names_are_judged_before_the_durations(self):
        blade = _array(_two_buckets())
        module = _module(_base_params(bucket="logs*", keep_previous_for="xd"))
        _run(module, blade)
        module.fail_json.assert_called_once_with(msg=ONE_BUCKET.format("logs*"))

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("option", DURATION_OPTIONS)
    @pytest.mark.parametrize("value", ["30d", "2w", "30D", "2W", "007d", "0d", "0w"])
    def test_whole_number_of_days_or_weeks_is_taken(self, value, option, check_mode):
        blade = _array(_two_buckets())
        params = _base_params(bucket="bkt", prefix="tmp/")
        params[option] = value
        module = _module(params, check_mode=check_mode)
        _run(module, blade)

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("option", DURATION_OPTIONS)
    @pytest.mark.parametrize("value", ["xd", "", "1.5d", "10"])
    def test_removing_task_does_not_read_a_duration(self, value, option, check_mode):
        buckets = _two_buckets()
        blade = _array(buckets)
        params = _base_params(bucket="bkt", state="absent")
        params[option] = value
        module = _module(params, check_mode=check_mode)
        _run(module, blade)

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        assert _rule_names(buckets)["bkt"] == (["rule1"] if check_mode else [])


DESTROYED = "Bucket has been destroyed."


def _destroyed_bucket_msg(bucket, name):
    return (
        "Bucket {0} is destroyed. The array hides the lifecycle rules of a "
        "destroyed bucket until it is recovered, so lifecycle rule {1} is taken "
        "as absent.".format(bucket, name)
    )


def _with_destroyed(blade, *destroyed):
    """Mark buckets of a stand-in array as destroyed.

    The array returns a destroyed bucket as that, and refuses to read its
    rules.
    """
    get_buckets = blade.get_buckets.side_effect
    get_rules = blade.get_buckets_lifecycle_policies_rules.side_effect

    def buckets(names=None, **kwargs):
        res = get_buckets(names=names, **kwargs)
        if res.status_code == 200:
            for item in res.items:
                item.destroyed = item.name in destroyed
        return res

    def rules(bucket_names, names, **kwargs):
        res = get_buckets(names=bucket_names)
        if res.status_code == 200 and [
            item for item in res.items if item.name in destroyed
        ]:
            return _response(400, message=DESTROYED)
        return get_rules(bucket_names, names, **kwargs)

    blade.get_buckets = Mock(side_effect=buckets)
    blade.get_buckets_lifecycle_policies_rules = Mock(side_effect=rules)
    return blade


class TestAbsentRuleOfADestroyedBucket:
    """state=absent changes nothing for a rule of a destroyed bucket.

    The array hides the rules of a destroyed bucket and refuses to read
    them, so the task has no rule to delete. It says so and does not fail.
    The rule is read as before, and the answer of the array decides: any
    other refusal of that read fails the task.
    """

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "bucket,stored",
        [("logs", "logs"), (" LOGS ", "logs"), (REALM_BUCKET, REALM_BUCKET)],
    )
    @pytest.mark.parametrize("name", ["rule1", "RULE1", "rule9", "rule*"])
    def test_rule_of_a_destroyed_bucket_is_no_change(
        self, name, bucket, stored, check_mode
    ):
        buckets = _two_buckets()
        blade = _with_destroyed(_array(buckets), stored)
        module = _module(
            _base_params(bucket=bucket, name=name, state="absent"),
            check_mode=check_mode,
        )
        _run(module, blade)

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(
            changed=False, msg=_destroyed_bucket_msg(bucket, name)
        )
        module.warn.assert_not_called()
        # the read the task always sent, under the stored name of the bucket
        blade.get_buckets_lifecycle_policies_rules.assert_called_once_with(
            bucket_names=[stored], names=[name]
        )
        assert _no_rule_written(blade)
        assert _rule_names(buckets) == _rule_names(_two_buckets())

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_any_other_refusal_of_the_read_still_fails(self, check_mode):
        # the bucket is read back as destroyed, but the read of its rules is
        # refused for another reason: the state of the rule is not known
        blade = _with_destroyed(_array(_two_buckets()), "logs")
        blade.get_buckets_lifecycle_policies_rules = Mock(
            return_value=_response(400, message="Internal error.")
        )
        module = _module(
            _base_params(bucket="logs", state="absent"), check_mode=check_mode
        )
        _run(module, blade)

        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg="Failed to read lifecycle rule rule1 for bucket logs. Error: "
            "Internal error."
        )
        assert _no_rule_written(blade)

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_answer_of_the_rule_read_decides(self, check_mode):
        # a bucket that is destroyed after it was read: the read of its
        # rules says so
        blade = _array(_two_buckets())
        blade.get_buckets_lifecycle_policies_rules = Mock(
            return_value=_response(400, message=DESTROYED)
        )
        module = _module(
            _base_params(bucket="logs", state="absent"), check_mode=check_mode
        )
        _run(module, blade)

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(
            changed=False, msg=_destroyed_bucket_msg("logs", "rule1")
        )
        assert _no_rule_written(blade)

    def test_array_refuses_to_read_the_rules_of_a_destroyed_bucket(self):
        blade = _with_destroyed(_array(_two_buckets()), "logs")
        res = blade.get_buckets_lifecycle_policies_rules(
            bucket_names=["logs"], names=["rule1"]
        )
        assert (res.status_code, res.errors[0].message) == (400, DESTROYED)

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_rule_of_a_bucket_that_is_not_destroyed_is_deleted(self, check_mode):
        buckets = _two_buckets()
        blade = _with_destroyed(_array(buckets), "bkt")
        module = _module(
            _base_params(bucket="logs", state="absent"), check_mode=check_mode
        )
        _run(module, blade)

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        assert blade.delete_buckets_lifecycle_policies_rules.call_count == (
            0 if check_mode else 1
        )

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_name_of_no_rule_is_settled_first(self, check_mode):
        blade = _with_destroyed(_array(_two_buckets()), "logs")
        module = _module(
            _base_params(bucket="logs", name="rule1,", state="absent"),
            check_mode=check_mode,
        )
        _run(module, blade)

        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once_with(_no_name("name", "rule1,"))
        module.login.assert_not_called()

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_state_present_fails_with_the_message_of_the_array_as_before(
        self, check_mode
    ):
        blade = _with_destroyed(_array(_two_buckets()), "logs")
        module = _module(
            _base_params(bucket="logs", keep_previous_for="9d"), check_mode=check_mode
        )
        _run(module, blade)

        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg="Failed to read lifecycle rule rule1 for bucket logs. Error: "
            + DESTROYED
        )
        assert _no_rule_written(blade)
