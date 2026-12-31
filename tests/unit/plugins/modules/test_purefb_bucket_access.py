# Copyright: (c) 2026, Everpure Ansible Team <pure-ansible-team@everpuredata.com>
# GNU General Public License v3.0+ (see COPYING.GPLv3 or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Unit tests for purefb_bucket_access module."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import sys
import fnmatch
import importlib
import multiprocessing
import ctypes
from collections import defaultdict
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

from plugins.modules.purefb_bucket_access import (
    _ACCESS_ACTIONS_FALLBACK,
    _ACCESS_RULES,
    _CORS_RULES,
    _check_actions,
    _temp_rule_name,
    _valid_actions,
    delete_access_policy,
    delete_cors_policy,
    main,
)
from plugins.module_utils.version import LooseVersion as RealLooseVersion

MOD = "plugins.modules.purefb_bucket_access"
BUCKET = "bkt"
RULE = "rule1"
# The name a rule is posted under while it is being replaced.
TEMP = RULE + "tmp"
_ALL_METHODS = ["GET", "PUT", "HEAD", "POST", "DELETE"]

# A cut-down array catalogue (GET /object-store-access-policy-actions).
_CATALOGUE = ["s3:*", "s3:GetObject", "s3:PutObjectTagging", "s3:GetBucketPolicy"]

# Actions Purity//FB 4.8.8 publishes that the old static choices list lacked.
_NEWER_ACTIONS = [
    "s3:DeleteObjectTagging",
    "s3:DeleteObjectVersionTagging",
    "s3:GetBucketCORS",
    "s3:GetBucketPolicy",
    "s3:GetBucketPolicyStatus",
    "s3:GetBucketPublicAccessBlock",
    "s3:PutObjectTagging",
    "s3:PutObjectVersionTagging",
]


def _module(**overrides):
    """Build a mock AnsibleModule for a bucket access policy task."""
    module = Mock()
    module.check_mode = False
    module.params = defaultdict(
        lambda: None,
        {
            "state": "present",
            "policy_type": "access",
            "name": BUCKET,
            "rule": RULE,
            "actions": ["s3:GetObject"],
            "resources": ["*"],
            "effect": "allow",
            "principals": True,
            "methods": _ALL_METHODS,
            "origins": ["*"],
            "headers": ["*"],
            "context": "",
        },
    )
    module.params.update(overrides)
    module.fail_json = Mock(side_effect=SystemExit("fail_json called"))
    module.exit_json = Mock(side_effect=SystemExit("exit_json called"))
    return module


@pytest.fixture(autouse=True)
def fleet_helper():
    """Run the module with context_not_in_fleet() itself.

    module_utils is a stand-in here, and a stand-in for this helper would
    answer every refused read as an array that is not in the fleet.
    """
    common = importlib.import_module("plugins.module_utils.common")
    with patch(MOD + ".context_not_in_fleet", common.context_not_in_fleet):
        yield


def _response(status=200, items=None, total=None):
    res = Mock()
    res.status_code = status
    # The message of a refusal is given by the get_error_message() stand-in.
    res.errors = []
    if items is not None:
        res.items = items
        res.total_item_count = len(items) if total is None else total
    elif total is not None:
        res.total_item_count = total
    return res


def _catalogue_response(names=None, status=200):
    items = []
    for name in names or []:
        action = Mock()
        action.name = name
        items.append(action)
    return _response(status, items)


class _Rule:
    """A stored policy rule as the SDK returns it (plain attributes)."""

    def __init__(self, name, **attrs):
        self.name = name
        self.__dict__.update(attrs)


def _copy_rule(template, name):
    attrs = dict((k, v) for k, v in template.__dict__.items() if k != "name")
    return _Rule(name, **attrs)


def _stored_rule(actions=None, resources=None, all_principals=True, name=RULE):
    """Build a bucket access policy rule as the array returns it."""
    return _Rule(
        name,
        actions=actions if actions is not None else ["s3:GetObject"],
        resources=resources if resources is not None else [BUCKET + "/*"],
        effect="allow",
        principals=_Rule("principals", all=all_principals),
    )


def _stored_cors_rule(methods=None, origins=None, headers=None, name=RULE):
    """Build a CORS policy rule as the array returns it."""
    return _Rule(
        name,
        allowed_methods=methods if methods is not None else _ALL_METHODS,
        allowed_origins=origins if origins is not None else ["*"],
        allowed_headers=headers if headers is not None else ["*"],
    )


def _bucket(name=BUCKET):
    """A bucket as GET /buckets returns it; name is the array's own spelling."""
    bucket = Mock()
    bucket.name = name
    return bucket


def _wire_policy(
    blade,
    kind,
    rules=(),
    policy_exists=True,
    stored=None,
    post_status=200,
    delete_status=200,
    readback_status=200,
    policy_status=200,
    rules_status=200,
    policy_delete_status=200,
):
    """Back one policy kind's SDK methods with a small in-memory store.

    rules: the rules already on the array. stored: the content the array
    keeps for every rule that is POSTed (a rule matching the default request
    when None). The *_status knobs make a call fail; a list gives one status
    per call, in order. blade.policy_state["policy"] tells whether the
    bucket has the policy.
    """
    store = dict((rule.name, rule) for rule in rules)
    state = {"policy": policy_exists}

    def _status(knob):
        if isinstance(knob, list):
            return knob.pop(0) if knob else 200
        return knob

    def get_policies(bucket_names, **kwargs):
        if policy_status != 200:
            return _response(policy_status)
        return _response(200, [Mock()] if state["policy"] else [])

    def post_policies(bucket_names, **kwargs):
        state["policy"] = True
        return _response(200)

    def delete_policies(bucket_names, **kwargs):
        if policy_delete_status != 200:
            return _response(policy_delete_status)
        state["policy"] = False
        store.clear()
        return _response(200)

    def get_rules(bucket_names, names=None, **kwargs):
        if names is None:
            if rules_status != 200:
                return _response(rules_status)
            return _response(200, list(store.values()))
        status = _status(readback_status)
        if status != 200:
            return _response(status)
        if names[0] not in store:
            return _response(400)
        return _response(200, [store[names[0]]])

    def post_rules(bucket_names, names, rule, **kwargs):
        status = _status(post_status)
        if status != 200:
            return _response(status)
        store[names[0]] = _copy_rule(stored, names[0])
        return _response(200)

    def delete_rules(bucket_names, names, **kwargs):
        status = _status(delete_status)
        if status != 200:
            return _response(status)
        store.pop(names[0], None)
        return _response(200)

    getattr(blade, kind["get_policies"]).side_effect = get_policies
    getattr(blade, kind["post_policies"]).side_effect = post_policies
    getattr(blade, kind["delete_policies"]).side_effect = delete_policies
    getattr(blade, kind["get_rules"]).side_effect = get_rules
    getattr(blade, kind["post_rules"]).side_effect = post_rules
    getattr(blade, kind["delete_rules"]).side_effect = delete_rules
    blade.rule_store = store
    blade.policy_state = state


def _blade(
    catalogue=None,
    rule_exists=False,
    policy_exists=True,
    stored=None,
    existing=None,
    extra_rules=(),
    bucket=BUCKET,
    **knobs
):
    """Build a mock blade for main() with a bucket access policy fake.

    rule_exists: the rule is already on the array (existing, or a matching
    s3:GetObject rule) when main() first looks for it. stored: what the array
    keeps for a POSTed rule (defaults to a rule that matches the default
    request). extra_rules: other rules already in the policy. bucket: the
    name the array returns for the bucket. knobs: the failure switches of
    _wire_policy.
    """
    blade = Mock()
    blade.get_fleets.return_value = _response(400)
    blade.get_buckets.return_value = _response(200, [_bucket(bucket)])
    blade.get_object_store_access_policy_actions.return_value = _catalogue_response(
        _CATALOGUE if catalogue is None else catalogue
    )
    rules = list(extra_rules)
    if rule_exists:
        rules.append(existing if existing is not None else _stored_rule())
    _wire_policy(
        blade,
        _ACCESS_RULES,
        rules=rules,
        policy_exists=policy_exists,
        stored=stored if stored is not None else _stored_rule(),
        **knobs
    )
    return blade


def _cors_blade(
    rule_exists=False,
    policy_exists=True,
    stored=None,
    existing=None,
    bucket=BUCKET,
    **knobs
):
    """Build a mock blade for main() with a CORS policy fake."""
    blade = Mock()
    blade.get_fleets.return_value = _response(400)
    blade.get_buckets.return_value = _response(200, [_bucket(bucket)])
    rules = []
    if rule_exists:
        rules.append(existing if existing is not None else _stored_cors_rule())
    _wire_policy(
        blade,
        _CORS_RULES,
        rules=rules,
        policy_exists=policy_exists,
        stored=stored if stored is not None else _stored_cors_rule(),
        **knobs
    )
    return blade


def _run(mock_ansible_module, mock_get_system, module, blade, outcome):
    """Run main() with this module and blade; outcome is exit_json or fail_json."""
    mock_ansible_module.return_value = module
    mock_get_system.return_value = blade
    with pytest.raises(SystemExit, match=outcome):
        main()


def _write_sequence(blade, kind):
    """The rule POST and DELETE calls made on blade, in order, as (verb, name)."""
    verbs = {kind["post_rules"]: "post", kind["delete_rules"]: "delete"}
    return [
        (verbs[name], kwargs["names"][0])
        for name, args, kwargs in blade.mock_calls
        if name in verbs
    ]


@patch("plugins.modules.purefb_bucket_access.LooseVersion", RealLooseVersion)
class TestCheckActions:
    """Rule actions are validated against the array's catalogue, not a frozen list."""

    def test_actions_in_the_array_catalogue_are_accepted(self):
        module = _module(actions=["s3:PutObjectTagging", "s3:GetBucketPolicy"])
        blade = _blade()

        _check_actions(module, blade, "2.30")

        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        blade.get_object_store_access_policy_actions.assert_called_once_with()

    def test_unknown_actions_are_named(self):
        module = _module(actions=["s3:GetObject", "s3:Bogus", "s3:Nope"])
        blade = _blade()

        with pytest.raises(SystemExit):
            _check_actions(module, blade, "2.30")

        msg = module.fail_json.call_args[1]["msg"]
        assert msg.startswith(
            "Unknown bucket access policy action(s): s3:Bogus, s3:Nope. "
        )
        assert "Valid actions: s3:*, s3:GetBucketPolicy, s3:GetObject" in msg

    def test_catalogue_error_falls_back_to_the_built_in_list(self):
        """The built-in list knows the object tagging and bucket policy actions."""
        module = _module(actions=["s3:PutObjectTagging", "s3:GetBucketCORS"])
        blade = _blade()
        blade.get_object_store_access_policy_actions.return_value = _response(400)

        _check_actions(module, blade, "2.30")

        module.fail_json.assert_not_called()
        module.warn.assert_called_once()
        assert module.warn.call_args[0][0].startswith(
            "Could not read the array's access policy action list, "
            "validating against the collection's built-in list. Error: "
        )

    def test_built_in_list_still_rejects_unknown_actions(self):
        module = _module(actions=["s3:GetObject", "s3:Bogus"])
        blade = _blade()
        blade.get_object_store_access_policy_actions.return_value = _response(400)

        with pytest.raises(SystemExit):
            _check_actions(module, blade, "2.30")

        assert "s3:Bogus" in module.fail_json.call_args[1]["msg"]

    def test_empty_catalogue_falls_back_to_the_built_in_list(self):
        module = _module()
        blade = _blade(catalogue=[])

        valid = _valid_actions(module, blade, "2.30")

        assert valid == list(_ACCESS_ACTIONS_FALLBACK)
        module.warn.assert_called_once()
        assert module.warn.call_args[0][0].endswith(
            "built-in list. The array returned an empty list."
        )

    def test_below_rest_2_2_never_asks_the_array(self):
        module = _module()
        blade = _blade()

        _check_actions(module, blade, "2.1")

        blade.get_object_store_access_policy_actions.assert_not_called()
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()

    def test_no_actions_means_no_lookup(self):
        module = _module(actions=None)
        blade = _blade()

        _check_actions(module, blade, "2.30")

        blade.get_object_store_access_policy_actions.assert_not_called()
        module.fail_json.assert_not_called()

    def test_fleet_context_is_sent_with_the_lookup(self):
        module = _module(context="array-b")
        blade = _blade()

        _check_actions(module, blade, "2.30")

        blade.get_object_store_access_policy_actions.assert_called_once_with(
            context_names=["array-b"]
        )

    def test_context_is_not_sent_below_rest_2_17(self):
        module = _module(context="array-b")
        blade = _blade()

        _check_actions(module, blade, "2.16")

        blade.get_object_store_access_policy_actions.assert_called_once_with()

    @pytest.mark.parametrize("action", _NEWER_ACTIONS)
    def test_built_in_list_knows_the_newer_actions(self, action):
        assert action in _ACCESS_ACTIONS_FALLBACK

    def test_built_in_list_matches_the_4_8_8_catalogue_size(self):
        assert len(_ACCESS_ACTIONS_FALLBACK) == 40
        assert len(set(_ACCESS_ACTIONS_FALLBACK)) == 40


@patch("plugins.modules.purefb_bucket_access.LooseVersion", RealLooseVersion)
@patch("plugins.modules.purefb_bucket_access.HAS_PYPURECLIENT", True)
@patch("plugins.modules.purefb_bucket_access.get_rest_api_version", return_value="2.30")
@patch("plugins.modules.purefb_bucket_access.purefb_argument_spec", return_value={})
@patch("plugins.modules.purefb_bucket_access.get_system")
@patch("plugins.modules.purefb_bucket_access.AnsibleModule")
class TestMainActions:
    """main() asks the array about the actions before any rule write."""

    def test_argspec_has_no_static_action_choices(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(actions=["s3:PutObjectTagging"])
        mock_ansible_module.return_value = module
        blade = _blade(stored=_stored_rule(actions=["s3:PutObjectTagging"]))
        mock_get_system.return_value = blade

        with pytest.raises(SystemExit, match="exit_json"):
            main()

        spec = mock_ansible_module.call_args[0][0]
        assert "choices" not in spec["actions"]
        assert spec["actions"]["default"] == ["s3:GetObject"]
        rule = blade.post_buckets_bucket_access_policies_rules.call_args[1]
        assert rule["bucket_names"] == [BUCKET]
        assert rule["names"] == [RULE]
        module.exit_json.assert_called_once_with(changed=True)

    def test_unknown_action_fails_before_any_write(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(actions=["s3:GetObject", "s3:NotAnAction"])
        mock_ansible_module.return_value = module
        blade = _blade()
        mock_get_system.return_value = blade

        with pytest.raises(SystemExit, match="fail_json"):
            main()

        msg = module.fail_json.call_args[1]["msg"]
        assert msg.startswith(
            "Unknown bucket access policy action(s): s3:NotAnAction. "
        )
        blade.post_buckets_bucket_access_policies.assert_not_called()
        blade.post_buckets_bucket_access_policies_rules.assert_not_called()
        blade.delete_buckets_bucket_access_policies_rules.assert_not_called()

    def test_unknown_action_fails_in_check_mode_too(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(actions=["s3:NotAnAction"])
        module.check_mode = True
        mock_ansible_module.return_value = module
        blade = _blade()
        mock_get_system.return_value = blade

        with pytest.raises(SystemExit, match="fail_json"):
            main()

        assert "s3:NotAnAction" in module.fail_json.call_args[1]["msg"]
        module.exit_json.assert_not_called()

    def test_actions_are_not_checked_on_delete(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(state="absent", actions=["s3:NotAnAction"])
        mock_ansible_module.return_value = module
        blade = _blade(rule_exists=True)
        mock_get_system.return_value = blade

        with pytest.raises(SystemExit, match="exit_json"):
            main()

        blade.get_object_store_access_policy_actions.assert_not_called()
        blade.delete_buckets_bucket_access_policies_rules.assert_called_once()
        module.exit_json.assert_called_once_with(changed=True)

    def test_actions_are_not_checked_for_cors_policies(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(policy_type="cors")
        blade = _cors_blade(policy_exists=True)

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        blade.get_object_store_access_policy_actions.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    def test_create_posts_policy_then_rule(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module()
        mock_ansible_module.return_value = module
        blade = _blade(policy_exists=False)
        mock_get_system.return_value = blade

        with pytest.raises(SystemExit, match="exit_json"):
            main()

        blade.post_buckets_bucket_access_policies.assert_called_once_with(
            bucket_names=[BUCKET]
        )
        blade.post_buckets_bucket_access_policies_rules.assert_called_once()
        module.exit_json.assert_called_once_with(changed=True)

    def test_create_in_check_mode_writes_nothing(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module()
        module.check_mode = True
        mock_ansible_module.return_value = module
        blade = _blade(policy_exists=False)
        mock_get_system.return_value = blade

        with pytest.raises(SystemExit, match="exit_json"):
            main()

        blade.get_object_store_access_policy_actions.assert_called_once()
        blade.post_buckets_bucket_access_policies.assert_not_called()
        blade.post_buckets_bucket_access_policies_rules.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    def test_matching_rule_is_idempotent(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module()
        mock_ansible_module.return_value = module
        blade = _blade(rule_exists=True)
        mock_get_system.return_value = blade

        with pytest.raises(SystemExit, match="exit_json"):
            main()

        blade.post_buckets_bucket_access_policies_rules.assert_not_called()
        blade.delete_buckets_bucket_access_policies_rules.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_differing_rule_is_replaced(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(actions=["s3:GetObject", "s3:PutObjectTagging"])
        blade = _blade(
            rule_exists=True,
            stored=_stored_rule(actions=["s3:GetObject", "s3:PutObjectTagging"]),
        )

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        # The replacement is posted under a temporary name before the existing
        # rule is deleted; TestReplace covers the failure paths.
        assert _write_sequence(blade, _ACCESS_RULES) == [
            ("post", TEMP),
            ("delete", RULE),
            ("post", RULE),
            ("delete", TEMP),
        ]
        module.exit_json.assert_called_once_with(changed=True)

    def test_coerced_rule_is_reported(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        """The array keeps s3:GetObject alone out of a longer list; the module
        says what was kept instead of replacing the rule on every run."""
        module = _module(actions=["s3:GetObject", "s3:PutObjectTagging"])
        mock_ansible_module.return_value = module
        blade = _blade(stored=_stored_rule(actions=["s3:GetObject"]))
        mock_get_system.return_value = blade

        with pytest.raises(SystemExit, match="fail_json"):
            main()

        kwargs = module.fail_json.call_args[1]
        assert kwargs["changed"] is True
        assert "was not stored as requested" in kwargs["msg"]
        assert "actions=['s3:GetObject']" in kwargs["msg"]

    def test_array_refusal_is_reported(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        """A catalogue action the bucket policy does not support is refused by
        the array; its message reaches the user."""
        module = _module(actions=["s3:PutObjectTagging"])
        mock_ansible_module.return_value = module
        blade = _blade(post_status=400)
        mock_get_system.return_value = blade

        with patch(
            "plugins.modules.purefb_bucket_access.get_error_message",
            return_value="Invalid rule for a bucket access policy.",
        ):
            with pytest.raises(SystemExit, match="fail_json"):
                main()

        msg = module.fail_json.call_args[1]["msg"]
        assert msg.startswith(
            "Failed to create access policy rule rule1 in policy bkt."
        )
        assert msg.endswith("Error: Invalid rule for a bucket access policy.")

    def test_deny_is_refused_before_the_array_is_asked(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(effect="deny")
        mock_ansible_module.return_value = module
        blade = _blade()
        mock_get_system.return_value = blade

        with pytest.raises(SystemExit, match="fail_json"):
            main()

        assert "only supports 'allow'" in module.fail_json.call_args[1]["msg"]
        mock_get_system.assert_not_called()

    def test_delete_missing_rule_is_idempotent(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(state="absent")
        mock_ansible_module.return_value = module
        blade = _blade(rule_exists=False)
        mock_get_system.return_value = blade

        with pytest.raises(SystemExit, match="exit_json"):
            main()

        blade.delete_buckets_bucket_access_policies_rules.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_old_array_is_refused_before_any_lookup(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        mock_version.return_value = "2.11"
        module = _module()
        mock_ansible_module.return_value = module
        blade = _blade()
        mock_get_system.return_value = blade

        with pytest.raises(SystemExit, match="fail_json"):
            main()

        assert "2.12" in module.fail_json.call_args[1]["msg"]
        blade.get_object_store_access_policy_actions.assert_not_called()
        blade.post_buckets_bucket_access_policies_rules.assert_not_called()

    def test_missing_bucket_is_refused_before_any_lookup(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module()
        mock_ansible_module.return_value = module
        blade = _blade()
        blade.get_buckets.return_value = _response(400)
        mock_get_system.return_value = blade

        with patch(
            "plugins.modules.purefb_bucket_access.get_error_message",
            return_value="Bucket does not exist.",
        ):
            with pytest.raises(SystemExit, match="fail_json"):
                main()

        assert module.fail_json.call_args[1]["msg"] == (
            "Bucket bkt does not exist, or is destroyed."
        )
        blade.get_object_store_access_policy_actions.assert_not_called()

    def test_fleet_context_reaches_the_lookup(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(context="array-b")
        mock_ansible_module.return_value = module
        blade = _blade()
        mock_get_system.return_value = blade

        with pytest.raises(SystemExit, match="exit_json"):
            main()

        blade.get_object_store_access_policy_actions.assert_called_once_with(
            context_names=["array-b"]
        )
        rule = blade.post_buckets_bucket_access_policies_rules.call_args[1]
        assert rule["context_names"] == ["array-b"]


_CHANGED_REQUEST = ["s3:GetObject", "s3:PutObjectTagging"]


@patch("plugins.modules.purefb_bucket_access.LooseVersion", RealLooseVersion)
@patch("plugins.modules.purefb_bucket_access.HAS_PYPURECLIENT", True)
@patch("plugins.modules.purefb_bucket_access.get_rest_api_version", return_value="2.30")
@patch("plugins.modules.purefb_bucket_access.purefb_argument_spec", return_value={})
@patch("plugins.modules.purefb_bucket_access.get_system")
@patch("plugins.modules.purefb_bucket_access.AnsibleModule")
class TestReplace:
    """A rule whose content differs is replaced through a temporary rule, so
    the existing rule survives a replacement the array refuses or coerces."""

    def test_refused_replacement_keeps_the_existing_rule(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(actions=["s3:PutObjectTagging"])
        blade = _blade(rule_exists=True, post_status=400)

        with patch(
            "plugins.modules.purefb_bucket_access.get_error_message",
            return_value="Invalid rule for a bucket access policy.",
        ):
            _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        kwargs = module.fail_json.call_args[1]
        assert kwargs["msg"] == (
            "Failed to replace access policy rule rule1 in policy bkt: the array "
            "refused the new rule and the existing rule was left unchanged. "
            "Error: Invalid rule for a bucket access policy."
        )
        assert "changed" not in kwargs
        assert _write_sequence(blade, _ACCESS_RULES) == [("post", TEMP)]
        assert blade.rule_store[RULE].actions == ["s3:GetObject"]

    def test_coerced_replacement_keeps_the_existing_rule(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        """The array keeps s3:GetObject alone out of the longer list; the
        temporary rule shows that, is removed, and the old rule stays."""
        module = _module(actions=_CHANGED_REQUEST)
        blade = _blade(rule_exists=True, stored=_stored_rule(actions=["s3:GetObject"]))

        _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        kwargs = module.fail_json.call_args[1]
        assert kwargs["msg"].startswith(
            "Access policy rule rule1 in policy bkt cannot be changed as requested: "
            "the array stored the new rule as actions=['s3:GetObject'], "
        )
        assert kwargs["msg"].endswith("The existing rule was left unchanged.")
        assert "changed" not in kwargs
        assert _write_sequence(blade, _ACCESS_RULES) == [
            ("post", TEMP),
            ("delete", TEMP),
        ]
        assert sorted(blade.rule_store) == [RULE]

    def test_temporary_name_in_use_fails_before_any_write(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(actions=_CHANGED_REQUEST)
        blade = _blade(rule_exists=True, extra_rules=[_stored_rule(name=TEMP)])

        _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        msg = module.fail_json.call_args[1]["msg"]
        assert "the temporary rule name rule1tmp is already in use" in msg
        assert _write_sequence(blade, _ACCESS_RULES) == []

    def test_replacement_in_check_mode_writes_nothing(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(actions=_CHANGED_REQUEST)
        module.check_mode = True
        blade = _blade(rule_exists=True)

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        assert _write_sequence(blade, _ACCESS_RULES) == []
        module.exit_json.assert_called_once_with(changed=True)

    def test_readback_failure_removes_the_temporary_rule(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(actions=_CHANGED_REQUEST)
        blade = _blade(rule_exists=True, readback_status=500)

        _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        kwargs = module.fail_json.call_args[1]
        assert (
            "the new rule could not be read back and the existing rule was left "
            "unchanged" in kwargs["msg"]
        )
        assert "changed" not in kwargs
        assert _write_sequence(blade, _ACCESS_RULES) == [
            ("post", TEMP),
            ("delete", TEMP),
        ]
        assert sorted(blade.rule_store) == [RULE]

    def test_existing_rule_delete_failure_removes_the_temporary_rule(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(actions=_CHANGED_REQUEST)
        blade = _blade(
            rule_exists=True,
            stored=_stored_rule(actions=_CHANGED_REQUEST),
            delete_status=[400, 200],
        )

        _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        kwargs = module.fail_json.call_args[1]
        assert "the existing rule could not be deleted" in kwargs["msg"]
        assert "could not be removed" not in kwargs["msg"]
        assert "changed" not in kwargs
        assert _write_sequence(blade, _ACCESS_RULES) == [
            ("post", TEMP),
            ("delete", RULE),
            ("delete", TEMP),
        ]
        assert sorted(blade.rule_store) == [RULE]

    def test_temporary_rule_cleanup_failure_is_noted(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(actions=_CHANGED_REQUEST)
        blade = _blade(
            rule_exists=True,
            stored=_stored_rule(actions=_CHANGED_REQUEST),
            delete_status=[400, 400],
        )

        _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        msg = module.fail_json.call_args[1]["msg"]
        assert "the existing rule could not be deleted" in msg
        assert "The temporary rule rule1tmp could not be removed." in msg

    def test_recreate_failure_names_the_temporary_rule(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(actions=_CHANGED_REQUEST)
        blade = _blade(
            rule_exists=True,
            stored=_stored_rule(actions=_CHANGED_REQUEST),
            post_status=[200, 400],
        )

        _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        kwargs = module.fail_json.call_args[1]
        assert kwargs["changed"] is True
        assert (
            "the requested rule is stored under the temporary name rule1tmp"
            in kwargs["msg"]
        )
        assert _write_sequence(blade, _ACCESS_RULES) == [
            ("post", TEMP),
            ("delete", RULE),
            ("post", RULE),
        ]
        assert sorted(blade.rule_store) == [TEMP]

    def test_temporary_rule_delete_failure_is_reported(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(actions=_CHANGED_REQUEST)
        blade = _blade(
            rule_exists=True,
            stored=_stored_rule(actions=_CHANGED_REQUEST),
            delete_status=[200, 400],
        )

        _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        kwargs = module.fail_json.call_args[1]
        assert kwargs["changed"] is True
        assert "the temporary rule rule1tmp could not be deleted" in kwargs["msg"]
        assert sorted(blade.rule_store) == [RULE, TEMP]


class TestTempRuleName:
    def test_short_name_gets_the_suffix(self):
        assert _temp_rule_name("rule1") == "rule1tmp"

    def test_long_name_stays_within_63_characters(self):
        assert _temp_rule_name("a" * 63) == "a" * 60 + "tmp"
        assert _temp_rule_name("b" * 61) == "b" * 60 + "tmp"
        assert _temp_rule_name("c" * 60) == "c" * 60 + "tmp"


@patch("plugins.modules.purefb_bucket_access.LooseVersion", RealLooseVersion)
@patch("plugins.modules.purefb_bucket_access.HAS_PYPURECLIENT", True)
@patch("plugins.modules.purefb_bucket_access.get_rest_api_version", return_value="2.30")
@patch("plugins.modules.purefb_bucket_access.purefb_argument_spec", return_value={})
@patch("plugins.modules.purefb_bucket_access.get_system")
@patch("plugins.modules.purefb_bucket_access.AnsibleModule")
class TestReads:
    """Policy and rule lookups fail on errors instead of treating them as
    "nothing there", in the create and the delete path alike."""

    def test_policy_read_error_fails_a_delete(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(state="absent")
        blade = _blade(rule_exists=True, policy_status=500)

        with patch(
            "plugins.modules.purefb_bucket_access.get_error_message",
            return_value="Internal error",
        ):
            _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        assert module.fail_json.call_args[1]["msg"] == (
            "Failed to read the access policy of bucket bkt. Error: Internal error"
        )
        blade.delete_buckets_bucket_access_policies_rules.assert_not_called()
        module.exit_json.assert_not_called()

    def test_rules_read_error_fails_a_delete(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(state="absent")
        blade = _blade(rule_exists=True, rules_status=500)

        with patch(
            "plugins.modules.purefb_bucket_access.get_error_message",
            return_value="Internal error",
        ):
            _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        assert module.fail_json.call_args[1]["msg"] == (
            "Failed to read the access policy rules of bucket bkt. "
            "Error: Internal error"
        )
        blade.delete_buckets_bucket_access_policies_rules.assert_not_called()

    def test_policy_read_error_fails_a_create_before_any_write(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module()
        blade = _blade(policy_status=500)

        _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        assert module.fail_json.call_args[1]["msg"].startswith(
            "Failed to read the access policy of bucket bkt."
        )
        blade.post_buckets_bucket_access_policies.assert_not_called()
        blade.post_buckets_bucket_access_policies_rules.assert_not_called()

    def test_rules_read_error_fails_a_create_before_any_write(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module()
        blade = _blade(rules_status=500)

        _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        assert module.fail_json.call_args[1]["msg"].startswith(
            "Failed to read the access policy rules of bucket bkt."
        )
        blade.post_buckets_bucket_access_policies_rules.assert_not_called()

    def test_missing_policy_skips_the_rule_listing(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module()
        blade = _blade(policy_exists=False)

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        listings = [
            call
            for call in blade.get_buckets_bucket_access_policies_rules.call_args_list
            if "names" not in call[1]
        ]
        assert listings == []
        module.exit_json.assert_called_once_with(changed=True)

    def test_created_rule_that_cannot_be_read_back_fails(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module()
        blade = _blade(readback_status=500)

        _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        kwargs = module.fail_json.call_args[1]
        assert kwargs["changed"] is True
        assert kwargs["msg"].startswith(
            "Access policy rule rule1 in policy bkt was created but could not be "
            "read back."
        )


@patch("plugins.modules.purefb_bucket_access.LooseVersion", RealLooseVersion)
@patch("plugins.modules.purefb_bucket_access.HAS_PYPURECLIENT", True)
@patch("plugins.modules.purefb_bucket_access.get_rest_api_version", return_value="2.30")
@patch("plugins.modules.purefb_bucket_access.purefb_argument_spec", return_value={})
@patch("plugins.modules.purefb_bucket_access.get_system")
@patch("plugins.modules.purefb_bucket_access.AnsibleModule")
class TestDelete:
    """state=absent deletes what exists, is idempotent and is accurate in
    check mode."""

    def test_delete_rule(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(state="absent")
        blade = _blade(rule_exists=True)

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        blade.delete_buckets_bucket_access_policies_rules.assert_called_once_with(
            bucket_names=[BUCKET], names=[RULE]
        )
        assert blade.rule_store == {}
        module.exit_json.assert_called_once_with(changed=True)

    def test_delete_rule_in_check_mode_reports_the_change(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(state="absent")
        module.check_mode = True
        blade = _blade(rule_exists=True)

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        blade.delete_buckets_bucket_access_policies_rules.assert_not_called()
        assert sorted(blade.rule_store) == [RULE]
        module.exit_json.assert_called_once_with(changed=True)

    def test_delete_missing_rule_in_check_mode_is_unchanged(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(state="absent")
        module.check_mode = True
        blade = _blade()

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        module.exit_json.assert_called_once_with(changed=False)

    def test_delete_rule_when_policy_is_missing_is_unchanged(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(state="absent")
        blade = _blade(policy_exists=False)

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        blade.get_buckets_bucket_access_policies_rules.assert_not_called()
        blade.delete_buckets_bucket_access_policies_rules.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_delete_rule_error_is_reported(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(state="absent")
        blade = _blade(rule_exists=True, delete_status=400)

        with patch(
            "plugins.modules.purefb_bucket_access.get_error_message",
            return_value="Internal error",
        ):
            _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        assert module.fail_json.call_args[1]["msg"] == (
            "Failed to delete access policy rule rule1 for bucket bkt. "
            "Error: Internal error"
        )

    def test_delete_policy(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(state="absent", rule=None)
        blade = _blade()

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        blade.delete_buckets_bucket_access_policies.assert_called_once_with(
            bucket_names=[BUCKET]
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_delete_missing_policy_is_unchanged(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(state="absent", rule=None)
        blade = _blade(policy_exists=False)

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        blade.delete_buckets_bucket_access_policies.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_delete_policy_in_check_mode_writes_nothing(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(state="absent", rule=None)
        module.check_mode = True
        blade = _blade()

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        blade.delete_buckets_bucket_access_policies.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    def test_fleet_context_reaches_the_lookup_and_the_delete(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(state="absent", context="array-b")
        blade = _blade(rule_exists=True)

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        blade.get_buckets_bucket_access_policies.assert_called_once_with(
            bucket_names=[BUCKET], context_names=["array-b"]
        )
        blade.delete_buckets_bucket_access_policies_rules.assert_called_once_with(
            bucket_names=[BUCKET], names=[RULE], context_names=["array-b"]
        )


@patch("plugins.modules.purefb_bucket_access.LooseVersion", RealLooseVersion)
@patch("plugins.modules.purefb_bucket_access.HAS_PYPURECLIENT", True)
@patch("plugins.modules.purefb_bucket_access.get_rest_api_version", return_value="2.30")
@patch("plugins.modules.purefb_bucket_access.purefb_argument_spec", return_value={})
@patch("plugins.modules.purefb_bucket_access.get_system")
@patch("plugins.modules.purefb_bucket_access.AnsibleModule")
class TestCors:
    """CORS rules follow the same lookup, replace and delete flow."""

    def test_create_posts_policy_then_rule(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(policy_type="cors")
        blade = _cors_blade(policy_exists=False)

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        blade.post_buckets_cross_origin_resource_sharing_policies.assert_called_once_with(
            bucket_names=[BUCKET]
        )
        assert _write_sequence(blade, _CORS_RULES) == [("post", RULE)]
        blade.get_object_store_access_policy_actions.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    def test_matching_rule_is_idempotent(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(policy_type="cors")
        blade = _cors_blade(rule_exists=True)

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        assert _write_sequence(blade, _CORS_RULES) == []
        module.exit_json.assert_called_once_with(changed=False)

    def test_refused_replacement_keeps_the_existing_rule(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(policy_type="cors", methods=["GET"])
        blade = _cors_blade(rule_exists=True, post_status=400)

        with patch(
            "plugins.modules.purefb_bucket_access.get_error_message",
            return_value="Invalid rule for a bucket cross-origin resource sharing policy.",
        ):
            _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        kwargs = module.fail_json.call_args[1]
        assert kwargs["msg"] == (
            "Failed to replace CORS policy rule rule1 in policy bkt: the array "
            "refused the new rule and the existing rule was left unchanged. "
            "Error: Invalid rule for a bucket cross-origin resource sharing policy."
        )
        assert "changed" not in kwargs
        assert _write_sequence(blade, _CORS_RULES) == [("post", TEMP)]
        assert blade.rule_store[RULE].allowed_methods == _ALL_METHODS

    def test_replacement_goes_through_a_temporary_rule(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(policy_type="cors", methods=["GET"])
        blade = _cors_blade(rule_exists=True, stored=_stored_cors_rule(methods=["GET"]))

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        assert _write_sequence(blade, _CORS_RULES) == [
            ("post", TEMP),
            ("delete", RULE),
            ("post", RULE),
            ("delete", TEMP),
        ]
        assert sorted(blade.rule_store) == [RULE]
        module.exit_json.assert_called_once_with(changed=True)

    def test_coerced_rule_is_reported(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(policy_type="cors", origins=["https://example.com"])
        blade = _cors_blade()

        _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        kwargs = module.fail_json.call_args[1]
        assert kwargs["changed"] is True
        assert kwargs["msg"].startswith(
            "CORS policy rule rule1 in policy bkt was not stored as requested: "
            "the array kept methods="
        )
        assert "origins=['*']" in kwargs["msg"]

    def test_delete_missing_rule_is_unchanged(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(policy_type="cors", state="absent")
        blade = _cors_blade()

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        assert _write_sequence(blade, _CORS_RULES) == []
        module.exit_json.assert_called_once_with(changed=False)

    def test_delete_rule(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(policy_type="cors", state="absent")
        blade = _cors_blade(rule_exists=True)

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        blade.delete_buckets_cross_origin_resource_sharing_policies_rules.assert_called_once_with(
            bucket_names=[BUCKET], names=[RULE]
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_delete_policy(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(policy_type="cors", state="absent", rule=None)
        blade = _cors_blade()

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        blade.delete_buckets_cross_origin_resource_sharing_policies.assert_called_once_with(
            bucket_names=[BUCKET]
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_policy_read_error_fails(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(policy_type="cors", state="absent")
        blade = _cors_blade(policy_status=500)

        _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        assert module.fail_json.call_args[1]["msg"].startswith(
            "Failed to read the CORS policy of bucket bkt."
        )
        blade.delete_buckets_cross_origin_resource_sharing_policies_rules.assert_not_called()


REALM_BUCKET = "realm1::bkt"


class TestAccessRuleResources:
    """Stored rule resources carry the bucket name without its realm."""

    @pytest.mark.parametrize(
        "bucket, stored, requested, expected",
        [
            ("bkt", ["bkt/*"], ["*"], True),
            (REALM_BUCKET, ["bkt/*"], ["*"], True),
            (REALM_BUCKET, ["bkt/b/*", "bkt/a/*"], ["a/*", "b/*"], True),
            (REALM_BUCKET, ["other/*"], ["*"], False),
            (REALM_BUCKET, ["bkt/logs/*"], ["*"], False),
            ("bkt", ["bkt/logs/*"], ["*"], False),
        ],
    )
    def test_stored_resources_are_compared_with_the_bare_bucket_name(
        self, bucket, stored, requested, expected
    ):
        module = _module(name=bucket, resources=requested)
        rule = _stored_rule(resources=stored)

        assert _ACCESS_RULES["matches"](module, rule) is expected


@patch("plugins.modules.purefb_bucket_access.LooseVersion", RealLooseVersion)
@patch("plugins.modules.purefb_bucket_access.HAS_PYPURECLIENT", True)
@patch("plugins.modules.purefb_bucket_access.get_rest_api_version", return_value="2.30")
@patch("plugins.modules.purefb_bucket_access.purefb_argument_spec", return_value={})
@patch("plugins.modules.purefb_bucket_access.get_system")
@patch("plugins.modules.purefb_bucket_access.AnsibleModule")
class TestRealmBucket:
    """A bucket in a realm is named realm::bucket.

    The array accepts a rule resource only with the full bucket name and
    stores it with the bucket name without the realm: the rules of
    realm1::bkt read back with resources ["bkt/*"], exactly as those of an
    array-level bucket bkt do.
    """

    def test_matching_rule_is_idempotent(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(name=REALM_BUCKET)
        blade = _blade(bucket=REALM_BUCKET, rule_exists=True)

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        assert _write_sequence(blade, _ACCESS_RULES) == []
        blade.get_buckets_bucket_access_policies_rules.assert_called_once_with(
            bucket_names=[REALM_BUCKET]
        )
        module.exit_json.assert_called_once_with(changed=False)

    def test_matching_rule_in_check_mode_is_unchanged(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(name=REALM_BUCKET)
        module.check_mode = True
        blade = _blade(bucket=REALM_BUCKET, rule_exists=True)

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        assert _write_sequence(blade, _ACCESS_RULES) == []
        module.exit_json.assert_called_once_with(changed=False)

    def test_create_sends_the_realm_and_accepts_the_stored_rule(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(name=REALM_BUCKET)
        blade = _blade(bucket=REALM_BUCKET, policy_exists=False)

        with patch(
            "plugins.modules.purefb_bucket_access.BucketAccessPolicyRulePost"
        ) as mock_body:
            _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        # The array refuses "bkt/*" in the request for a bucket in a realm.
        assert mock_body.call_args[1]["resources"] == ["realm1::bkt/*"]
        blade.post_buckets_bucket_access_policies.assert_called_once_with(
            bucket_names=[REALM_BUCKET]
        )
        posted = blade.post_buckets_bucket_access_policies_rules.call_args[1]
        assert posted["bucket_names"] == [REALM_BUCKET]
        assert posted["names"] == [RULE]
        assert posted["rule"] is mock_body.return_value
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    def test_create_in_check_mode_writes_nothing(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(name=REALM_BUCKET)
        module.check_mode = True
        blade = _blade(bucket=REALM_BUCKET)

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        assert _write_sequence(blade, _ACCESS_RULES) == []
        module.exit_json.assert_called_once_with(changed=True)

    def test_differing_rule_is_replaced(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(name=REALM_BUCKET)
        blade = _blade(
            bucket=REALM_BUCKET,
            rule_exists=True,
            existing=_stored_rule(all_principals=False),
        )

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        assert _write_sequence(blade, _ACCESS_RULES) == [
            ("post", TEMP),
            ("delete", RULE),
            ("post", RULE),
            ("delete", TEMP),
        ]
        module.exit_json.assert_called_once_with(changed=True)

    def test_coerced_rule_is_still_reported(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(
            name=REALM_BUCKET, actions=["s3:GetObject", "s3:PutObjectTagging"]
        )
        blade = _blade(
            bucket=REALM_BUCKET, stored=_stored_rule(actions=["s3:GetObject"])
        )

        _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        kwargs = module.fail_json.call_args[1]
        assert kwargs["changed"] is True
        assert kwargs["msg"].startswith(
            "Access policy rule rule1 in policy realm1::bkt was not stored as "
            "requested: the array kept actions=['s3:GetObject'], "
            "resources=['bkt/*'], all_principals=True."
        )

    def test_delete_rule(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(name=REALM_BUCKET, state="absent")
        blade = _blade(bucket=REALM_BUCKET, rule_exists=True)

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        blade.delete_buckets_bucket_access_policies_rules.assert_called_once_with(
            bucket_names=[REALM_BUCKET], names=[RULE]
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_delete_policy(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(name=REALM_BUCKET, state="absent", rule=None)
        blade = _blade(bucket=REALM_BUCKET, rule_exists=True)

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        blade.delete_buckets_bucket_access_policies.assert_called_once_with(
            bucket_names=[REALM_BUCKET]
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_cors_rule_is_created_and_then_unchanged(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        blade = _cors_blade(bucket=REALM_BUCKET, policy_exists=False)
        for expected in (True, False):
            module = _module(name=REALM_BUCKET, policy_type="cors")

            _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

            module.exit_json.assert_called_once_with(changed=expected)
        policies = blade.post_buckets_cross_origin_resource_sharing_policies
        policies.assert_called_once_with(bucket_names=[REALM_BUCKET])
        assert _write_sequence(blade, _CORS_RULES) == [("post", RULE)]


@patch("plugins.modules.purefb_bucket_access.LooseVersion", RealLooseVersion)
@patch("plugins.modules.purefb_bucket_access.HAS_PYPURECLIENT", True)
@patch("plugins.modules.purefb_bucket_access.get_rest_api_version", return_value="2.30")
@patch("plugins.modules.purefb_bucket_access.purefb_argument_spec", return_value={})
@patch("plugins.modules.purefb_bucket_access.get_system")
@patch("plugins.modules.purefb_bucket_access.AnsibleModule")
class TestStoredBucketName:
    """The bucket is read once and its stored name is used from then on.

    The array finds a bucket whatever the letter case of the name and
    returns the stored spelling; a rule resource with any other spelling of
    the bucket name is refused.
    """

    def test_other_letter_case_matches_the_stored_rule(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(name="BKT")
        blade = _blade(rule_exists=True)

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        blade.get_buckets.assert_called_once_with(names=["BKT"], destroyed=False)
        assert _write_sequence(blade, _ACCESS_RULES) == []
        module.exit_json.assert_called_once_with(changed=False)

    def test_other_letter_case_posts_the_stored_spelling(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(name="REALM1::Bkt")
        blade = _blade(bucket=REALM_BUCKET)

        with patch(
            "plugins.modules.purefb_bucket_access.BucketAccessPolicyRulePost"
        ) as mock_body:
            _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        assert mock_body.call_args[1]["resources"] == ["realm1::bkt/*"]
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize(
        "error", ["Bucket does not exist.", "Bucket has been destroyed."]
    )
    def test_missing_or_destroyed_bucket_is_reported_as_absent(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version, error
    ):
        module = _module(name=REALM_BUCKET)
        blade = _blade()
        blade.get_buckets.return_value = _response(400)

        with patch(
            "plugins.modules.purefb_bucket_access.get_error_message",
            return_value=error,
        ):
            _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        assert module.fail_json.call_args[1]["msg"] == (
            "Bucket realm1::bkt does not exist, or is destroyed."
        )
        blade.get_buckets_bucket_access_policies.assert_not_called()

    def test_refused_bucket_read_reports_the_array_message(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module()
        blade = _blade()
        blade.get_buckets.return_value = _response(403)

        with patch(
            "plugins.modules.purefb_bucket_access.get_error_message",
            return_value="Operation not permitted.",
        ):
            _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        assert module.fail_json.call_args[1]["msg"] == (
            "Failed to read bucket bkt. Error: Operation not permitted."
        )
        blade.get_buckets_bucket_access_policies.assert_not_called()

    def test_empty_bucket_read_is_reported_as_absent(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module()
        blade = _blade()
        blade.get_buckets.return_value = _response(200, [])

        _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        assert module.fail_json.call_args[1]["msg"] == (
            "Bucket bkt does not exist, or is destroyed."
        )
        blade.get_buckets_bucket_access_policies.assert_not_called()

    def test_fleet_context_reaches_the_bucket_read(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(context="array-b", state="absent")
        blade = _blade()

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        blade.get_buckets.assert_called_once_with(
            names=[BUCKET], destroyed=False, context_names=["array-b"]
        )

    def test_context_is_not_sent_below_rest_2_17(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        """The name of the array itself: the task is carried out on it."""
        mock_version.return_value = "2.16"
        module = _module(context="array-b", state="absent")
        blade = _blade()
        blade.get_arrays.return_value = _response(200, [_bucket("array-b")])

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        blade.get_buckets.assert_called_once_with(names=[BUCKET], destroyed=False)


# Every SDK call that reads or writes a bucket policy or one of its rules.
_POLICY_CALLS = [
    kind[call]
    for kind in (_ACCESS_RULES, _CORS_RULES)
    for call in (
        "get_policies",
        "post_policies",
        "delete_policies",
        "get_rules",
        "post_rules",
        "delete_rules",
    )
]


def _assert_no_policy_call(blade):
    for call in _POLICY_CALLS:
        getattr(blade, call).assert_not_called()


@patch("plugins.modules.purefb_bucket_access.LooseVersion", RealLooseVersion)
@patch("plugins.modules.purefb_bucket_access.HAS_PYPURECLIENT", True)
@patch("plugins.modules.purefb_bucket_access.get_rest_api_version", return_value="2.30")
@patch("plugins.modules.purefb_bucket_access.purefb_argument_spec", return_value={})
@patch("plugins.modules.purefb_bucket_access.get_system")
@patch("plugins.modules.purefb_bucket_access.AnsibleModule")
class TestOneNamedBucket:
    """A task manages the policy of the one bucket it names.

    GET /buckets reads * in a name as a pattern (bk* finds bkt) and a comma
    as the separator of a list of names, ignoring an empty entry (bkt, finds
    bkt), and answers with every bucket that matches. No bucket name holds
    either character, so such a name is refused before the array is
    contacted. A delete for such a name reports no change instead, see
    TestAbsentNameOfNoBucket. A bucket the array returns under another name
    is never taken either.
    """

    @pytest.mark.parametrize("task", [{}, {"policy_type": "cors"}])
    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "name",
        ["bkt,", ",bkt", "bkt,bkt2", "realm1::bkt,", ",realm1::bkt", " bkt , ", ","],
    )
    def test_name_with_a_comma_is_refused_before_the_array_is_contacted(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_spec,
        mock_version,
        name,
        check_mode,
        task,
    ):
        module = _module(name=name, **task)
        module.check_mode = check_mode
        blade = _blade(rule_exists=True)
        _wire_policy(blade, _CORS_RULES, rules=[_stored_cors_rule()])

        _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        assert module.fail_json.call_args[1]["msg"] == (
            "{0} is not the name of one bucket: the array reads a comma as the "
            "separator of a list of names. A pattern or a list of names is not "
            "accepted, a task manages the policy of one bucket.".format(name)
        )
        mock_get_system.assert_not_called()
        blade.get_buckets.assert_not_called()
        _assert_no_policy_call(blade)

    @pytest.mark.parametrize("task", [{}, {"policy_type": "cors"}])
    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("name", ["bk*", "*", "realm1::*", "*::bkt", "realm1::bk*"])
    def test_pattern_is_refused_before_the_array_is_contacted(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_spec,
        mock_version,
        name,
        check_mode,
        task,
    ):
        module = _module(name=name, **task)
        module.check_mode = check_mode
        blade = _blade(rule_exists=True)
        _wire_policy(blade, _CORS_RULES, rules=[_stored_cors_rule()])

        _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        assert module.fail_json.call_args[1]["msg"] == (
            "{0} is not the name of one bucket: the array reads * as a pattern. "
            "A pattern or a list of names is not accepted, a task manages the "
            "policy of one bucket.".format(name)
        )
        mock_get_system.assert_not_called()
        blade.get_buckets.assert_not_called()
        _assert_no_policy_call(blade)

    @pytest.mark.parametrize("name", ["bkt,", "bk*"])
    def test_unsupported_effect_is_still_reported_first(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version, name
    ):
        module = _module(name=name, effect="deny")
        blade = _blade()

        _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        assert "only supports 'allow'" in module.fail_json.call_args[1]["msg"]
        mock_get_system.assert_not_called()

    @pytest.mark.parametrize("name", ["bkt,", "bk*"])
    def test_missing_sdk_is_still_reported_first(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version, name
    ):
        module = _module(name=name)
        blade = _blade()

        with patch("plugins.modules.purefb_bucket_access.HAS_PYPURECLIENT", False):
            _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        assert module.fail_json.call_args[1]["msg"] == (
            "py-pure-client sdk is required for this module"
        )
        mock_get_system.assert_not_called()

    @pytest.mark.parametrize(
        "found, matched",
        [
            (["bkt2"], "bucket bkt2"),
            (["bkt2", "bkt3"], "2 buckets"),
            (["realm1::bkt"], "bucket realm1::bkt"),
        ],
    )
    @pytest.mark.parametrize("task", [{}, {"state": "absent", "rule": None}])
    def test_bucket_returned_under_another_name_is_not_taken(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_spec,
        mock_version,
        task,
        found,
        matched,
    ):
        module = _module(**task)
        blade = _blade(rule_exists=True)
        blade.get_buckets.return_value = _response(
            200, [_bucket(bucket) for bucket in found]
        )

        _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        assert module.fail_json.call_args[1]["msg"] == (
            "bkt is not the name of one bucket: the array matches it to {0}. "
            "A pattern or a list of names is not accepted, a task manages the "
            "policy of one bucket.".format(matched)
        )
        _assert_no_policy_call(blade)

    @pytest.mark.parametrize(
        "name, stored",
        [
            (" bkt ", "bkt"),
            ("BKT", "bkt"),
            (" REALM1::Bkt ", REALM_BUCKET),
        ],
    )
    def test_spellings_the_array_reads_as_the_bucket_are_accepted(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_spec,
        mock_version,
        name,
        stored,
    ):
        module = _module(name=name)
        blade = _blade(bucket=stored, rule_exists=True)

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        blade.get_buckets.assert_called_once_with(names=[name], destroyed=False)
        blade.get_buckets_bucket_access_policies_rules.assert_called_once_with(
            bucket_names=[stored]
        )
        assert _write_sequence(blade, _ACCESS_RULES) == []
        module.exit_json.assert_called_once_with(changed=False)


_EMPTY_RULE = "rule is an empty string, which is not the name of a rule."
# What a delete of such a rule reports, as its message and as a warning.
_NOTHING_DELETED = (
    "rule is an empty string, which is not the name of a rule, so nothing is "
    "deleted. To delete the whole {0} of bucket bkt leave rule out."
)
# An empty string, and what is one once the blanks around it are taken off.
_NO_RULE_NAMES = ["", " ", "  \t "]
_NO_RULE_IDS = ["empty", "blank", "blanks_and_tab"]


@patch("plugins.modules.purefb_bucket_access.LooseVersion", RealLooseVersion)
@patch("plugins.modules.purefb_bucket_access.HAS_PYPURECLIENT", True)
@patch("plugins.modules.purefb_bucket_access.get_rest_api_version", return_value="2.30")
@patch("plugins.modules.purefb_bucket_access.purefb_argument_spec", return_value={})
@patch("plugins.modules.purefb_bucket_access.get_system")
@patch("plugins.modules.purefb_bucket_access.AnsibleModule")
class TestEmptyRule:
    """rule given as an empty string is not read as no rule.

    Only a task without rule deletes the whole policy. An empty string, and
    a rule that holds only blanks, is the name of no rule: the answer is
    known before the array is contacted. A delete has nothing to delete and
    reports no change with a warning; a create is refused. Check mode gives
    the same answer.
    """

    @pytest.mark.parametrize(
        "task, label",
        [
            ({}, "access policy"),
            ({"policy_type": "cors"}, "CORS policy"),
        ],
    )
    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("rule", _NO_RULE_NAMES, ids=_NO_RULE_IDS)
    def test_delete_of_an_empty_rule_is_no_change_with_a_warning(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_spec,
        mock_version,
        rule,
        check_mode,
        task,
        label,
    ):
        module = _module(state="absent", rule=rule, **task)
        module.check_mode = check_mode
        blade = _blade(rule_exists=True)
        _wire_policy(blade, _CORS_RULES, rules=[_stored_cors_rule()])

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        text = _NOTHING_DELETED.format(label)
        module.exit_json.assert_called_once_with(changed=False, msg=text)
        module.warn.assert_called_once_with(text)
        module.fail_json.assert_not_called()
        mock_get_system.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("task", [{}, {"policy_type": "cors"}])
    @pytest.mark.parametrize("rule", _NO_RULE_NAMES, ids=_NO_RULE_IDS)
    def test_delete_of_an_empty_rule_does_not_need_the_array(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version, rule, task
    ):
        """No bucket has a rule without a name, whatever the array would answer."""
        module = _module(state="absent", rule=rule, **task)
        mock_get_system.side_effect = SystemExit("fail_json called")

        _run(mock_ansible_module, mock_get_system, module, Mock(), "exit_json")

        assert module.exit_json.call_args[1]["changed"] is False
        module.fail_json.assert_not_called()

    @pytest.mark.parametrize("task", [{}, {"policy_type": "cors"}])
    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("rule", [None, RULE, " " + RULE + " ", "rule2"])
    def test_other_deletes_give_no_warning(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_spec,
        mock_version,
        rule,
        check_mode,
        task,
    ):
        module = _module(state="absent", rule=rule, **task)
        module.check_mode = check_mode
        blade = _blade(rule_exists=True)
        _wire_policy(blade, _CORS_RULES, rules=[_stored_cors_rule()])

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=rule != "rule2")

    @pytest.mark.parametrize("task", [{}, {"policy_type": "cors"}])
    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("rule", _NO_RULE_NAMES, ids=_NO_RULE_IDS)
    def test_empty_rule_is_not_created(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_spec,
        mock_version,
        rule,
        check_mode,
        task,
    ):
        module = _module(rule=rule, **task)
        module.check_mode = check_mode
        blade = _blade(policy_exists=False)
        _wire_policy(
            blade, _CORS_RULES, policy_exists=False, stored=_stored_cors_rule()
        )

        _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        assert module.fail_json.call_args[1]["msg"] == _EMPTY_RULE
        module.warn.assert_not_called()
        mock_get_system.assert_not_called()
        blade.get_buckets.assert_not_called()
        _assert_no_policy_call(blade)

    @pytest.mark.parametrize(
        "task, delete_policies",
        [
            ({}, "delete_buckets_bucket_access_policies"),
            (
                {"policy_type": "cors"},
                "delete_buckets_cross_origin_resource_sharing_policies",
            ),
        ],
    )
    def test_task_without_rule_still_deletes_the_policy(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_spec,
        mock_version,
        task,
        delete_policies,
    ):
        module = _module(state="absent", rule=None, **task)
        blade = _blade(rule_exists=True)
        _wire_policy(blade, _CORS_RULES, rules=[_stored_cors_rule()])

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        getattr(blade, delete_policies).assert_called_once_with(bucket_names=[BUCKET])
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize(
        "delete, kind",
        [
            (delete_access_policy, _ACCESS_RULES),
            (delete_cors_policy, _CORS_RULES),
        ],
        ids=["access", "cors"],
    )
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_delete_takes_an_empty_rule_for_a_rule(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_spec,
        mock_version,
        check_mode,
        delete,
        kind,
    ):
        """The delete itself deletes the whole policy only without a rule."""
        module = _module(state="absent", rule="")
        module.check_mode = check_mode
        blade = _blade(rule_exists=True)
        _wire_policy(blade, _CORS_RULES, rules=[_stored_cors_rule()])

        with pytest.raises(SystemExit, match="exit_json"):
            delete(module, blade)

        getattr(blade, kind["delete_policies"]).assert_not_called()
        assert _write_sequence(blade, kind) == []
        assert sorted(blade.rule_store) == [RULE]
        module.exit_json.assert_called_once_with(changed=False)

    def test_unsupported_effect_is_still_reported_first(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(rule="", effect="deny")
        blade = _blade()

        _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        assert "only supports 'allow'" in module.fail_json.call_args[1]["msg"]
        mock_get_system.assert_not_called()

    def test_name_that_is_not_one_bucket_is_still_reported_first(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(name="bk*", rule="")
        blade = _blade()

        _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        assert module.fail_json.call_args[1]["msg"].startswith(
            "bk* is not the name of one bucket"
        )
        module.warn.assert_not_called()
        mock_get_system.assert_not_called()

    def test_delete_for_a_name_of_no_bucket_has_one_warning(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        """The name settles the delete before the rule is looked at."""
        module = _module(name="bk*", state="absent", rule="")
        blade = _blade()

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        module.warn.assert_called_once_with(
            "name 'bk*' is not the name of one object: the array reads a comma "
            "as a separator of names and * as a pattern. Nothing was removed."
        )
        module.exit_json.assert_called_once_with(changed=False)
        module.fail_json.assert_not_called()
        mock_get_system.assert_not_called()

    def test_missing_sdk_is_still_reported_first(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(state="absent", rule="")
        blade = _blade()

        with patch("plugins.modules.purefb_bucket_access.HAS_PYPURECLIENT", False):
            _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        assert module.fail_json.call_args[1]["msg"] == (
            "py-pure-client sdk is required for this module"
        )
        module.warn.assert_not_called()


# A rule name with blanks around it, and per policy kind: the task, the
# blade, the SDK table and a stored rule that differs from the request.
_PADDED = " " + RULE + "  "
_RULE_KINDS = [
    (
        {},
        _blade,
        _ACCESS_RULES,
        lambda: _stored_rule(resources=[BUCKET + "/old/*"]),
    ),
    (
        {"policy_type": "cors"},
        _cors_blade,
        _CORS_RULES,
        lambda: _stored_cors_rule(methods=["GET"]),
    ),
]
_RULE_KIND_IDS = ["access", "cors"]


@patch("plugins.modules.purefb_bucket_access.LooseVersion", RealLooseVersion)
@patch("plugins.modules.purefb_bucket_access.HAS_PYPURECLIENT", True)
@patch("plugins.modules.purefb_bucket_access.get_rest_api_version", return_value="2.30")
@patch("plugins.modules.purefb_bucket_access.purefb_argument_spec", return_value={})
@patch("plugins.modules.purefb_bucket_access.get_system")
@patch("plugins.modules.purefb_bucket_access.AnsibleModule")
class TestRuleNameBlanks:
    """Blanks around rule are not part of the name.

    The array takes a rule name without the blanks around it and stores it
    that way, so the module does the same before it looks for the rule: a
    padded name and the bare name are the same rule in every state.
    """

    @pytest.mark.parametrize(
        "task, make_blade, kind, differs", _RULE_KINDS, ids=_RULE_KIND_IDS
    )
    def test_matching_rule_is_unchanged(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_spec,
        mock_version,
        task,
        make_blade,
        kind,
        differs,
    ):
        module = _module(rule=_PADDED, **task)
        blade = make_blade(rule_exists=True)

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        assert _write_sequence(blade, kind) == []
        assert sorted(blade.rule_store) == [RULE]
        module.exit_json.assert_called_once_with(changed=False)

    @pytest.mark.parametrize(
        "task, make_blade, kind, differs", _RULE_KINDS, ids=_RULE_KIND_IDS
    )
    @pytest.mark.parametrize("padded", [_PADDED, "\t" + RULE + "\n"])
    def test_new_rule_is_posted_without_the_blanks(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_spec,
        mock_version,
        padded,
        task,
        make_blade,
        kind,
        differs,
    ):
        module = _module(rule=padded, **task)
        blade = make_blade()

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        assert _write_sequence(blade, kind) == [("post", RULE)]
        assert sorted(blade.rule_store) == [RULE]
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize(
        "task, make_blade, kind, differs", _RULE_KINDS, ids=_RULE_KIND_IDS
    )
    def test_differing_rule_is_replaced(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_spec,
        mock_version,
        task,
        make_blade,
        kind,
        differs,
    ):
        module = _module(rule=_PADDED, **task)
        blade = make_blade(rule_exists=True, existing=differs())

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        assert _write_sequence(blade, kind) == [
            ("post", TEMP),
            ("delete", RULE),
            ("post", RULE),
            ("delete", TEMP),
        ]
        assert sorted(blade.rule_store) == [RULE]
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize(
        "task, make_blade, kind, differs", _RULE_KINDS, ids=_RULE_KIND_IDS
    )
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_rule_is_deleted(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_spec,
        mock_version,
        check_mode,
        task,
        make_blade,
        kind,
        differs,
    ):
        module = _module(state="absent", rule=_PADDED, **task)
        module.check_mode = check_mode
        blade = make_blade(rule_exists=True)

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        getattr(blade, kind["delete_policies"]).assert_not_called()
        if check_mode:
            assert _write_sequence(blade, kind) == []
            assert sorted(blade.rule_store) == [RULE]
        else:
            assert _write_sequence(blade, kind) == [("delete", RULE)]
            assert blade.rule_store == {}
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize(
        "task, make_blade, kind, differs", _RULE_KINDS, ids=_RULE_KIND_IDS
    )
    def test_missing_rule_is_unchanged(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_spec,
        mock_version,
        task,
        make_blade,
        kind,
        differs,
    ):
        module = _module(state="absent", rule=_PADDED, **task)
        blade = make_blade()

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        getattr(blade, kind["delete_policies"]).assert_not_called()
        assert _write_sequence(blade, kind) == []
        module.exit_json.assert_called_once_with(changed=False)

    def test_refusal_names_the_rule_without_the_blanks(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(rule=_PADDED)
        blade = _blade(post_status=400)

        with patch(
            "plugins.modules.purefb_bucket_access.get_error_message",
            return_value="Invalid rule for a bucket access policy.",
        ):
            _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        assert module.fail_json.call_args[1]["msg"] == (
            "Failed to create access policy rule rule1 in policy bkt. "
            "Error: Invalid rule for a bucket access policy."
        )
        assert _write_sequence(blade, _ACCESS_RULES) == [("post", RULE)]

    def test_missing_bucket_names_the_rule_without_the_blanks(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(state="absent", rule=_PADDED)
        blade = _blade()
        blade.get_buckets.return_value = _response(400)

        with patch(
            "plugins.modules.purefb_bucket_access.get_error_message",
            return_value="Bucket does not exist.",
        ):
            _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        module.exit_json.assert_called_once_with(
            changed=False,
            msg="The array reports that bucket bkt does not exist, so its access "
            "policy rule rule1 is taken as absent.",
        )

    def test_blanks_inside_the_name_are_kept(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        refusal = (
            "Bucket Access Policy Rule name must be between 1 and 63 characters "
            "(alphanumeric) in length and begin and end with a letter or number. "
            "The name must include at least one letter."
        )
        module = _module(rule=" a b ")
        blade = _blade(post_status=400)

        with patch(
            "plugins.modules.purefb_bucket_access.get_error_message",
            return_value=refusal,
        ):
            _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        assert module.fail_json.call_args[1]["msg"] == (
            "Failed to create access policy rule a b in policy bkt. Error: " + refusal
        )
        assert _write_sequence(blade, _ACCESS_RULES) == [("post", "a b")]


def _policy_calls(blade, kind):
    """The policy and rule writes made on blade for one kind, in order."""
    verbs = {
        kind["post_policies"]: "post policy",
        kind["delete_policies"]: "delete policy",
        kind["post_rules"]: "post rule",
        kind["delete_rules"]: "delete rule",
    }
    return [verbs[name] for name, args, kwargs in blade.mock_calls if name in verbs]


# What the array answers for a rule it does not support, per policy kind.
_ARRAY_REFUSAL = {
    "access policy": "Invalid rule for a bucket access policy.",
    "CORS policy": "Invalid rule for a bucket cross-origin resource sharing policy.",
}
_REFUSED = "Failed to create {0} rule rule1 in policy bkt. Error: {1}"
_REMOVED = " The {0} that was created for the rule has been removed."
_NOT_REMOVED = (
    " The {0} that was created for the rule could not be removed and is left on "
    "the bucket without a rule. Error: Internal error."
)


@patch("plugins.modules.purefb_bucket_access.LooseVersion", RealLooseVersion)
@patch("plugins.modules.purefb_bucket_access.HAS_PYPURECLIENT", True)
@patch("plugins.modules.purefb_bucket_access.get_rest_api_version", return_value="2.30")
@patch("plugins.modules.purefb_bucket_access.purefb_argument_spec", return_value={})
@patch("plugins.modules.purefb_bucket_access.get_system")
@patch("plugins.modules.purefb_bucket_access.AnsibleModule")
class TestRefusedNewRule:
    """A policy the task created for a rule does not outlive a refused rule.

    The policy of a bucket is created before its first rule is posted. When
    the array then refuses the rule, the policy this task created is removed
    again. A policy that was there before the task is never removed.
    """

    @pytest.mark.parametrize(
        "task, make_blade, kind, differs", _RULE_KINDS, ids=_RULE_KIND_IDS
    )
    def test_policy_created_for_the_rule_is_removed(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_spec,
        mock_version,
        task,
        make_blade,
        kind,
        differs,
    ):
        module = _module(**task)
        blade = make_blade(policy_exists=False, post_status=400)

        with patch(
            "plugins.modules.purefb_bucket_access.get_error_message",
            return_value=_ARRAY_REFUSAL[kind["label"]],
        ):
            _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        kwargs = module.fail_json.call_args[1]
        assert kwargs["msg"] == _REFUSED.format(
            kind["label"], _ARRAY_REFUSAL[kind["label"]]
        ) + _REMOVED.format(kind["label"])
        assert "changed" not in kwargs
        assert _policy_calls(blade, kind) == [
            "post policy",
            "post rule",
            "delete policy",
        ]
        getattr(blade, kind["delete_policies"]).assert_called_once_with(
            bucket_names=[BUCKET]
        )
        assert blade.policy_state["policy"] is False

    def test_removal_carries_the_fleet_context(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(context="array-b")
        blade = _blade(policy_exists=False, post_status=400)

        _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        blade.delete_buckets_bucket_access_policies.assert_called_once_with(
            bucket_names=[BUCKET], context_names=["array-b"]
        )

    @pytest.mark.parametrize(
        "task, make_blade, kind, differs", _RULE_KINDS, ids=_RULE_KIND_IDS
    )
    def test_failed_removal_is_reported(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_spec,
        mock_version,
        task,
        make_blade,
        kind,
        differs,
    ):
        module = _module(**task)
        blade = make_blade(
            policy_exists=False, post_status=400, policy_delete_status=400
        )

        with patch(
            "plugins.modules.purefb_bucket_access.get_error_message",
            side_effect=[_ARRAY_REFUSAL[kind["label"]], "Internal error."],
        ):
            _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        kwargs = module.fail_json.call_args[1]
        assert kwargs["msg"] == _REFUSED.format(
            kind["label"], _ARRAY_REFUSAL[kind["label"]]
        ) + _NOT_REMOVED.format(kind["label"])
        assert kwargs["changed"] is True
        assert _policy_calls(blade, kind) == [
            "post policy",
            "post rule",
            "delete policy",
        ]
        assert blade.policy_state["policy"] is True

    @pytest.mark.parametrize(
        "task, make_blade, kind, differs", _RULE_KINDS, ids=_RULE_KIND_IDS
    )
    def test_policy_that_existed_without_a_rule_is_kept(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_spec,
        mock_version,
        task,
        make_blade,
        kind,
        differs,
    ):
        module = _module(**task)
        blade = make_blade(policy_exists=True, post_status=400)

        with patch(
            "plugins.modules.purefb_bucket_access.get_error_message",
            return_value=_ARRAY_REFUSAL[kind["label"]],
        ):
            _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        kwargs = module.fail_json.call_args[1]
        assert kwargs["msg"] == _REFUSED.format(
            kind["label"], _ARRAY_REFUSAL[kind["label"]]
        )
        assert "changed" not in kwargs
        assert _policy_calls(blade, kind) == ["post rule"]
        assert blade.policy_state["policy"] is True

    def test_policy_that_holds_another_rule_is_kept(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module()
        blade = _blade(extra_rules=[_stored_rule(name="other")], post_status=400)

        with patch(
            "plugins.modules.purefb_bucket_access.get_error_message",
            return_value=_ARRAY_REFUSAL["access policy"],
        ):
            _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        assert module.fail_json.call_args[1]["msg"] == _REFUSED.format(
            "access policy", _ARRAY_REFUSAL["access policy"]
        )
        assert _policy_calls(blade, _ACCESS_RULES) == ["post rule"]
        assert sorted(blade.rule_store) == ["other"]
        assert blade.policy_state["policy"] is True

    @pytest.mark.parametrize(
        "task, make_blade, kind, differs", _RULE_KINDS, ids=_RULE_KIND_IDS
    )
    def test_check_mode_sends_nothing(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_spec,
        mock_version,
        task,
        make_blade,
        kind,
        differs,
    ):
        module = _module(**task)
        module.check_mode = True
        blade = make_blade(policy_exists=False, post_status=400)

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        assert _policy_calls(blade, kind) == []
        module.exit_json.assert_called_once_with(changed=True)

    def test_refused_policy_is_not_followed_by_a_removal(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module()
        blade = _blade(policy_exists=False)
        blade.post_buckets_bucket_access_policies.side_effect = None
        blade.post_buckets_bucket_access_policies.return_value = _response(400)

        _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        assert module.fail_json.call_args[1]["msg"].startswith(
            "Failed to create the access policy of bucket bkt. Error: "
        )
        assert _policy_calls(blade, _ACCESS_RULES) == ["post policy"]

    @pytest.mark.parametrize(
        "task, make_blade, kind, differs", _RULE_KINDS, ids=_RULE_KIND_IDS
    )
    def test_new_policy_stays_with_its_rule(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_spec,
        mock_version,
        task,
        make_blade,
        kind,
        differs,
    ):
        module = _module(**task)
        blade = make_blade(policy_exists=False)

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        assert _policy_calls(blade, kind) == ["post policy", "post rule"]
        assert sorted(blade.rule_store) == [RULE]
        assert blade.policy_state["policy"] is True
        module.exit_json.assert_called_once_with(changed=True)

    def test_new_policy_stays_with_a_rule_stored_differently(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(actions=_CHANGED_REQUEST)
        blade = _blade(
            policy_exists=False, stored=_stored_rule(actions=["s3:GetObject"])
        )

        _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        kwargs = module.fail_json.call_args[1]
        assert kwargs["changed"] is True
        assert "was not stored as requested" in kwargs["msg"]
        assert _policy_calls(blade, _ACCESS_RULES) == ["post policy", "post rule"]
        assert sorted(blade.rule_store) == [RULE]


# Every way a delete can give rule, with the rule it names: None for the
# whole policy, an empty string for no rule at all.
_ABSENT_RULES = [
    (None, None),
    ("", ""),
    ("   ", ""),
    (RULE, RULE),
    (_PADDED, RULE),
    ("rule3", "rule3"),
]
_ABSENT_RULE_IDS = ["no_rule", "empty", "blanks", "named", "padded", "missing"]
_OTHER_RULE = "rule2"


@patch("plugins.modules.purefb_bucket_access.LooseVersion", RealLooseVersion)
@patch("plugins.modules.purefb_bucket_access.HAS_PYPURECLIENT", True)
@patch("plugins.modules.purefb_bucket_access.get_rest_api_version", return_value="2.30")
@patch("plugins.modules.purefb_bucket_access.purefb_argument_spec", return_value={})
@patch("plugins.modules.purefb_bucket_access.get_system")
@patch("plugins.modules.purefb_bucket_access.AnsibleModule")
class TestAbsentIsNotAFailure:
    """state absent ends without a failure and deletes only what it names.

    Whatever the task gives as rule, and whether the bucket has the policy
    or the rule or not, a delete reports a change or no change. It sends a
    delete only for the rule it names, or for the whole policy when it
    names none, and never in check mode.
    """

    @pytest.mark.parametrize(
        "task, make_blade, kind, differs", _RULE_KINDS, ids=_RULE_KIND_IDS
    )
    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("policy", ["no_policy", "no_rules", "rules"])
    @pytest.mark.parametrize("rule, named", _ABSENT_RULES, ids=_ABSENT_RULE_IDS)
    def test_delete_of_what_the_task_names(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_spec,
        mock_version,
        rule,
        named,
        policy,
        check_mode,
        task,
        make_blade,
        kind,
        differs,
    ):
        module = _module(state="absent", rule=rule, **task)
        module.check_mode = check_mode
        blade = make_blade(
            rule_exists=policy == "rules", policy_exists=policy != "no_policy"
        )
        if policy == "rules":
            blade.rule_store[_OTHER_RULE] = _copy_rule(
                blade.rule_store[RULE], _OTHER_RULE
            )
        before = sorted(blade.rule_store)
        if named is None:
            changed = policy != "no_policy"
            sent = ["delete policy"]
        else:
            changed = named == RULE and policy == "rules"
            sent = ["delete rule"]
        if check_mode or not changed:
            sent = []

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is changed
        assert _policy_calls(blade, kind) == sent
        if sent == ["delete policy"]:
            assert blade.rule_store == {}
            assert blade.policy_state["policy"] is False
        elif sent == ["delete rule"]:
            assert _write_sequence(blade, kind) == [("delete", RULE)]
            assert sorted(blade.rule_store) == [_OTHER_RULE]
        else:
            assert sorted(blade.rule_store) == before
            assert blade.policy_state["policy"] is (policy != "no_policy")

    @pytest.mark.parametrize(
        "task, make_blade, kind, differs", _RULE_KINDS, ids=_RULE_KIND_IDS
    )
    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "knob", [{"policy_status": 400}, {"rules_status": 400}], ids=["policy", "rules"]
    )
    def test_refused_read_is_still_a_failure(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_spec,
        mock_version,
        knob,
        check_mode,
        task,
        make_blade,
        kind,
        differs,
    ):
        """What the array holds is not known, so the delete cannot say absent."""
        module = _module(state="absent", **task)
        module.check_mode = check_mode
        blade = make_blade(rule_exists=True, **knob)

        with patch(
            "plugins.modules.purefb_bucket_access.get_error_message",
            return_value="Internal error.",
        ):
            _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        assert module.fail_json.call_args[1]["msg"].startswith(
            "Failed to read the {0}".format(kind["label"])
        )
        assert module.fail_json.call_args[1]["msg"].endswith("Error: Internal error.")
        assert _policy_calls(blade, kind) == []
        assert sorted(blade.rule_store) == [RULE]


_NOT_ALL_PRINCIPALS = "Invalid rule for a bucket access policy."


@patch("plugins.modules.purefb_bucket_access.LooseVersion", RealLooseVersion)
@patch("plugins.modules.purefb_bucket_access.HAS_PYPURECLIENT", True)
@patch("plugins.modules.purefb_bucket_access.get_rest_api_version", return_value="2.30")
@patch("plugins.modules.purefb_bucket_access.purefb_argument_spec", return_value={})
@patch("plugins.modules.purefb_bucket_access.get_system")
@patch("plugins.modules.purefb_bucket_access.AnsibleModule")
class TestNotAllPrincipals:
    """principals false is sent as asked and the answer of the array reported.

    The array refuses a rule that is not for all principals, as the
    description of the option says.
    """

    def test_refused_new_rule_is_reported(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(principals=False)
        blade = _blade(post_status=400)

        with patch(
            "plugins.modules.purefb_bucket_access.get_error_message",
            return_value=_NOT_ALL_PRINCIPALS,
        ):
            _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        kwargs = module.fail_json.call_args[1]
        assert kwargs["msg"] == (
            "Failed to create access policy rule rule1 in policy bkt. "
            "Error: " + _NOT_ALL_PRINCIPALS
        )
        assert "changed" not in kwargs
        assert _write_sequence(blade, _ACCESS_RULES) == [("post", RULE)]
        assert blade.rule_store == {}

    def test_refused_replacement_keeps_the_existing_rule(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(principals=False)
        blade = _blade(rule_exists=True, post_status=400)

        with patch(
            "plugins.modules.purefb_bucket_access.get_error_message",
            return_value=_NOT_ALL_PRINCIPALS,
        ):
            _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        kwargs = module.fail_json.call_args[1]
        assert kwargs["msg"] == (
            "Failed to replace access policy rule rule1 in policy bkt: the array "
            "refused the new rule and the existing rule was left unchanged. "
            "Error: " + _NOT_ALL_PRINCIPALS
        )
        assert "changed" not in kwargs
        assert _write_sequence(blade, _ACCESS_RULES) == [("post", TEMP)]
        assert blade.rule_store[RULE].principals.all is True

    def test_check_mode_reports_a_change_and_sends_nothing(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(principals=False)
        module.check_mode = True
        blade = _blade(rule_exists=True, post_status=400)

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        assert _write_sequence(blade, _ACCESS_RULES) == []
        module.exit_json.assert_called_once_with(changed=True)


# state absent, per policy kind and with or without a rule: the task and the
# words its message uses for what the missing bucket does not have.
_ABSENT_TASKS = [
    ({"state": "absent"}, "access policy rule rule1"),
    ({"state": "absent", "rule": None}, "access policy"),
    ({"state": "absent", "policy_type": "cors"}, "CORS policy rule rule1"),
    ({"state": "absent", "policy_type": "cors", "rule": None}, "CORS policy"),
]


@patch("plugins.modules.purefb_bucket_access.LooseVersion", RealLooseVersion)
@patch("plugins.modules.purefb_bucket_access.HAS_PYPURECLIENT", True)
@patch("plugins.modules.purefb_bucket_access.get_rest_api_version", return_value="2.30")
@patch("plugins.modules.purefb_bucket_access.purefb_argument_spec", return_value={})
@patch("plugins.modules.purefb_bucket_access.get_system")
@patch("plugins.modules.purefb_bucket_access.AnsibleModule")
class TestAbsentWithoutBucket:
    """state absent on a bucket the array says does not exist is no change.

    A bucket that does not exist, or whose account does not exist, is read
    as 400 "Bucket does not exist." It has no policy and no rule, so a
    delete reports no change with a message that names the bucket. Any
    other answer to the bucket read fails the task as it does for present.
    What the message says, and the realm read behind it, is tested in
    TestAbsentHiddenOrMissing.
    """

    def test_fleet_context_reaches_the_bucket_read(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(context="array-b", state="absent")
        blade = _blade()
        blade.get_buckets.return_value = _response(400)

        with patch(
            "plugins.modules.purefb_bucket_access.get_error_message",
            return_value="Bucket does not exist.",
        ):
            _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        blade.get_buckets.assert_called_once_with(
            names=[BUCKET], destroyed=False, context_names=["array-b"]
        )
        module.exit_json.assert_called_once_with(
            changed=False,
            msg="The array reports that bucket bkt does not exist, so its access "
            "policy rule rule1 is taken as absent.",
        )
        blade.get_realms.assert_not_called()

    @pytest.mark.parametrize("task, what", _ABSENT_TASKS)
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_destroyed_bucket_still_fails(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_spec,
        mock_version,
        check_mode,
        task,
        what,
    ):
        module = _module(**task)
        module.check_mode = check_mode
        blade = _blade(rule_exists=True)
        blade.get_buckets.return_value = _response(400)

        with patch(
            "plugins.modules.purefb_bucket_access.get_error_message",
            return_value="Bucket has been destroyed.",
        ):
            _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        assert module.fail_json.call_args[1]["msg"] == (
            "Bucket bkt does not exist, or is destroyed."
        )
        module.exit_json.assert_not_called()
        _assert_no_policy_call(blade)

    @pytest.mark.parametrize(
        "status, error",
        [
            (403, "Operation not permitted."),
            (400, "Bucket was not found."),
            (400, "Missing or invalid parameter."),
            (400, "Cannot find array in fleet"),
        ],
    )
    @pytest.mark.parametrize("task, what", _ABSENT_TASKS)
    def test_any_other_refusal_of_the_bucket_read_still_fails(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_spec,
        mock_version,
        task,
        what,
        status,
        error,
    ):
        module = _module(**task)
        blade = _blade(rule_exists=True)
        blade.get_buckets.return_value = _response(status)

        with patch(
            "plugins.modules.purefb_bucket_access.get_error_message",
            return_value=error,
        ):
            _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        assert module.fail_json.call_args[1]["msg"] == (
            "Failed to read bucket bkt. Error: {0}".format(error)
        )
        module.exit_json.assert_not_called()
        _assert_no_policy_call(blade)

    def test_empty_bucket_read_still_fails(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(state="absent")
        blade = _blade()
        blade.get_buckets.return_value = _response(200, [])

        _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        assert module.fail_json.call_args[1]["msg"] == (
            "Bucket bkt does not exist, or is destroyed."
        )
        module.exit_json.assert_not_called()

    @pytest.mark.parametrize("policy_type", ["access", "cors"])
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_present_on_a_missing_bucket_still_fails(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_spec,
        mock_version,
        check_mode,
        policy_type,
    ):
        module = _module(policy_type=policy_type)
        module.check_mode = check_mode
        blade = _blade()
        blade.get_buckets.return_value = _response(400)

        with patch(
            "plugins.modules.purefb_bucket_access.get_error_message",
            return_value="Bucket does not exist.",
        ):
            _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        assert module.fail_json.call_args[1]["msg"] == (
            "Bucket bkt does not exist, or is destroyed."
        )
        module.exit_json.assert_not_called()
        _assert_no_policy_call(blade)

    @pytest.mark.parametrize("name", [BUCKET, REALM_BUCKET])
    def test_existing_bucket_is_still_deleted_from(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version, name
    ):
        module = _module(name=name, state="absent")
        blade = _blade(bucket=name, rule_exists=True)

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        assert _write_sequence(blade, _ACCESS_RULES) == [("delete", RULE)]
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize(
        "task, knob, error, message",
        [
            (
                {"state": "absent"},
                {"policy_status": 400},
                "The specified bucket does not exist.",
                "Failed to read the access policy of bucket bkt. Error: "
                "The specified bucket does not exist.",
            ),
            (
                {"state": "absent"},
                {"rules_status": 400},
                "Bucket does not exist.",
                "Failed to read the access policy rules of bucket bkt. Error: "
                "Bucket does not exist.",
            ),
            (
                {"state": "absent", "rule": None},
                {"policy_status": 400},
                "Bucket does not exist.",
                "Failed to read the access policy of bucket bkt. Error: "
                "Bucket does not exist.",
            ),
            (
                {"state": "absent", "policy_type": "cors"},
                {"rules_status": 400},
                "Bucket cross-origin resource sharing policy does not exist.",
                "Failed to read the CORS policy rules of bucket bkt. Error: "
                "Bucket cross-origin resource sharing policy does not exist.",
            ),
            (
                {"state": "absent", "policy_type": "cors", "rule": None},
                {"policy_status": 400},
                "Bucket does not exist.",
                "Failed to read the CORS policy of bucket bkt. Error: "
                "Bucket does not exist.",
            ),
        ],
    )
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_does_not_exist_from_a_policy_read_of_an_existing_bucket_still_fails(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_spec,
        mock_version,
        check_mode,
        task,
        knob,
        error,
        message,
    ):
        module = _module(**task)
        module.check_mode = check_mode
        if task.get("policy_type") == "cors":
            blade = _cors_blade(rule_exists=True, **knob)
            kind = _CORS_RULES
        else:
            blade = _blade(rule_exists=True, **knob)
            kind = _ACCESS_RULES

        with patch(
            "plugins.modules.purefb_bucket_access.get_error_message",
            return_value=error,
        ):
            _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        assert module.fail_json.call_args[1]["msg"] == message
        module.exit_json.assert_not_called()
        assert _write_sequence(blade, kind) == []
        getattr(blade, kind["delete_policies"]).assert_not_called()

    @pytest.mark.parametrize(
        "task",
        [
            {"state": "absent", "rule": "other1"},
            {"state": "absent", "policy_type": "cors"},
            {"state": "absent", "policy_type": "cors", "rule": None},
        ],
    )
    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("name", [BUCKET, REALM_BUCKET])
    def test_missing_rule_or_policy_of_an_existing_bucket_has_no_message(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_spec,
        mock_version,
        name,
        check_mode,
        task,
    ):
        module = _module(name=name, **task)
        module.check_mode = check_mode
        blade = _blade(bucket=name, rule_exists=True)
        _wire_policy(blade, _CORS_RULES, policy_exists=False)

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        module.exit_json.assert_called_once_with(changed=False)
        module.fail_json.assert_not_called()
        assert _write_sequence(blade, _ACCESS_RULES) == []
        assert _write_sequence(blade, _CORS_RULES) == []


# A small array: bucket bkt outside of any realm, in realm1 and in realm2,
# and the realms realm1, realm2 and realm3, of which realm3 is destroyed.
_ARRAY_BUCKETS = ["bkt", "realm1::bkt", "realm2::bkt"]
_ARRAY_REALMS = {"realm1": False, "realm2": False, "realm3": True}


def _refusal(text, status=400):
    """A refused read that carries the array's message."""
    res = _response(status)
    res.error_text = text
    error = Mock()
    error.message = text
    res.errors = [error]
    return res


def _error_text(res):
    """Stand-in for get_error_message: the message the answer carries."""
    return res.error_text


def _array_as_seen_by(scope=None):
    """Build a mock blade that answers reads as the array does for one identity.

    scope None is the array administrator, who is shown every bucket and
    every realm, a destroyed realm included. scope realm1 is an
    administrator scoped to that realm: the array answers 400 "Bucket does
    not exist." for a bucket outside of the realm as it does for a missing
    one, and lists a realm outside of the scope as nothing (200 without an
    item). A name that is no realm is answered 400 "Realm does not exist."
    for both identities.
    """
    blade = _blade(rule_exists=True)
    _wire_policy(blade, _CORS_RULES, rules=[_stored_cors_rule()])

    def shown(realm):
        return scope is None or realm == scope

    def get_buckets(names, **kwargs):
        wanted = names[0].strip().lower()
        if wanted in _ARRAY_BUCKETS and shown(wanted.rpartition("::")[0]):
            return _response(200, [_bucket(wanted)])
        return _refusal("Bucket does not exist.")

    def get_realms(names, **kwargs):
        wanted = names[0].strip().lower()
        if wanted not in _ARRAY_REALMS:
            return _refusal("Realm does not exist.")
        if not shown(wanted):
            return _response(200, [])
        realm = Mock()
        realm.name = wanted
        realm.destroyed = _ARRAY_REALMS[wanted]
        return _response(200, [realm])

    blade.get_buckets.side_effect = get_buckets
    blade.get_realms.side_effect = get_realms
    return blade


@patch("plugins.modules.purefb_bucket_access.get_error_message", _error_text)
@patch("plugins.modules.purefb_bucket_access.LooseVersion", RealLooseVersion)
@patch("plugins.modules.purefb_bucket_access.HAS_PYPURECLIENT", True)
@patch("plugins.modules.purefb_bucket_access.get_rest_api_version", return_value="2.30")
@patch("plugins.modules.purefb_bucket_access.purefb_argument_spec", return_value={})
@patch("plugins.modules.purefb_bucket_access.get_system")
@patch("plugins.modules.purefb_bucket_access.AnsibleModule")
class TestAbsentHiddenOrMissing:
    """state absent tells a bucket that is not shown from a missing one.

    The array answers "does not exist" for a bucket outside the scope of
    the identity of the task as it does for a missing bucket. For a bucket
    named realm::bucket the realm is read: a realm that is not shown fails
    the task, a realm that is shown or does not exist has no such bucket.
    A name without a realm has no realm to read, so the message passes on
    what the array answered.
    """

    @pytest.mark.parametrize("task, what", _ABSENT_TASKS)
    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "scope, name",
        [
            (None, "nothere"),
            ("realm1", "nothere"),
            ("realm1", "bkt"),
            ("realm1", " BKT "),
        ],
    )
    def test_name_without_a_realm_passes_on_what_the_array_said(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_spec,
        mock_version,
        scope,
        name,
        check_mode,
        task,
        what,
    ):
        module = _module(name=name, **task)
        module.check_mode = check_mode
        blade = _array_as_seen_by(scope)

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        module.exit_json.assert_called_once_with(
            changed=False,
            msg="The array reports that bucket {0} does not exist, so its {1} "
            "is taken as absent.".format(name, what),
        )
        module.fail_json.assert_not_called()
        blade.get_buckets.assert_called_once_with(names=[name], destroyed=False)
        blade.get_realms.assert_not_called()
        _assert_no_policy_call(blade)

    @pytest.mark.parametrize("task, what", _ABSENT_TASKS)
    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "scope, name, realm",
        [
            # the realm is shown and holds no such bucket
            (None, "realm1::nothere", "realm1"),
            ("realm1", "realm1::nothere", "realm1"),
            (None, " REALM2::Nothere ", "REALM2"),
            # a destroyed realm, which the array administrator is shown
            (None, "realm3::bkt", "realm3"),
            # no such realm
            (None, "realm4::bkt", "realm4"),
            ("realm1", "realm4::bkt", "realm4"),
            ("realm1", "realm 1::bkt", "realm 1"),
        ],
    )
    def test_bucket_of_a_shown_or_missing_realm_is_no_change(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_spec,
        mock_version,
        scope,
        name,
        realm,
        check_mode,
        task,
        what,
    ):
        module = _module(name=name, **task)
        module.check_mode = check_mode
        blade = _array_as_seen_by(scope)

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        module.exit_json.assert_called_once_with(
            changed=False,
            msg="Bucket {0} does not exist, so it has no {1}.".format(name, what),
        )
        module.fail_json.assert_not_called()
        blade.get_buckets.assert_called_once_with(names=[name], destroyed=False)
        blade.get_realms.assert_called_once_with(names=[realm])
        _assert_no_policy_call(blade)

    @pytest.mark.parametrize("task, what", _ABSENT_TASKS)
    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "name, realm",
        [
            ("realm2::bkt", "realm2"),
            ("realm2::nothere", "realm2"),
            (" REALM2::Bkt ", "REALM2"),
            ("realm3::bkt", "realm3"),
        ],
    )
    def test_bucket_of_a_realm_that_is_not_shown_fails(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_spec,
        mock_version,
        name,
        realm,
        check_mode,
        task,
        what,
    ):
        module = _module(name=name, **task)
        module.check_mode = check_mode
        blade = _array_as_seen_by("realm1")

        _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        assert module.fail_json.call_args[1]["msg"] == (
            "Bucket {0} cannot be looked up: realm {1} is not shown to the "
            "identity of this task.".format(name, realm)
        )
        module.exit_json.assert_not_called()
        blade.get_realms.assert_called_once_with(names=[realm])
        _assert_no_policy_call(blade)

    @pytest.mark.parametrize(
        "status, error",
        [(403, "Operation not permitted."), (400, "Cannot find array in fleet")],
    )
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_refused_realm_read_fails_with_the_array_message(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_spec,
        mock_version,
        check_mode,
        status,
        error,
    ):
        module = _module(name="realm2::bkt", state="absent")
        module.check_mode = check_mode
        blade = _array_as_seen_by("realm1")
        blade.get_realms.side_effect = None
        blade.get_realms.return_value = _refusal(error, status)

        _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        assert module.fail_json.call_args[1]["msg"] == (
            "Failed to read realm realm2. Error: {0}".format(error)
        )
        module.exit_json.assert_not_called()
        _assert_no_policy_call(blade)

    def test_no_realm_read_below_rest_2_19(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        mock_version.return_value = "2.18"
        module = _module(name="realm2::bkt", state="absent")
        blade = _array_as_seen_by("realm1")

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        module.exit_json.assert_called_once_with(
            changed=False,
            msg="The array reports that bucket realm2::bkt does not exist, so "
            "its access policy rule rule1 is taken as absent.",
        )
        blade.get_realms.assert_not_called()

    def test_realm_read_takes_no_fleet_context_below_rest_2_24(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        mock_version.return_value = "2.23"
        module = _module(name="realm2::bkt", state="absent")
        blade = _array_as_seen_by("realm1")

        _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        assert "realm realm2 is not shown" in module.fail_json.call_args[1]["msg"]
        blade.get_realms.assert_called_once_with(names=["realm2"])

    def test_no_realm_read_with_a_fleet_context_below_rest_2_24(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        mock_version.return_value = "2.23"
        module = _module(name="realm2::bkt", state="absent", context="array-b")
        blade = _array_as_seen_by("realm1")

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        module.exit_json.assert_called_once_with(
            changed=False,
            msg="The array reports that bucket realm2::bkt does not exist, so "
            "its access policy rule rule1 is taken as absent.",
        )
        blade.get_buckets.assert_called_once_with(
            names=["realm2::bkt"], destroyed=False, context_names=["array-b"]
        )
        blade.get_realms.assert_not_called()

    def test_fleet_context_reaches_the_realm_read_from_rest_2_24(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        mock_version.return_value = "2.24"
        module = _module(name="realm2::bkt", state="absent", context="array-b")
        blade = _array_as_seen_by("realm1")

        _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        assert "realm realm2 is not shown" in module.fail_json.call_args[1]["msg"]
        blade.get_realms.assert_called_once_with(
            names=["realm2"], context_names=["array-b"]
        )

    @pytest.mark.parametrize("state", ["absent", "present"])
    @pytest.mark.parametrize(
        "scope, name",
        [
            (None, "bkt"),
            (None, "realm1::bkt"),
            (None, "realm2::bkt"),
            ("realm1", "realm1::bkt"),
        ],
    )
    def test_bucket_that_is_found_reads_no_realm(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_spec,
        mock_version,
        scope,
        name,
        state,
    ):
        module = _module(name=name, state=state)
        blade = _array_as_seen_by(scope)

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        blade.get_realms.assert_not_called()
        module.exit_json.assert_called_once_with(changed=state == "absent")

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("name", ["bkt", "realm2::bkt", "realm4::bkt"])
    def test_present_reads_no_realm_and_still_fails(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_spec,
        mock_version,
        name,
        check_mode,
    ):
        module = _module(name=name)
        module.check_mode = check_mode
        blade = _array_as_seen_by("realm1")

        _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        assert module.fail_json.call_args[1]["msg"] == (
            "Bucket {0} does not exist, or is destroyed.".format(name)
        )
        blade.get_realms.assert_not_called()
        _assert_no_policy_call(blade)

    @pytest.mark.parametrize(
        "error, message",
        [
            (
                "Bucket has been destroyed.",
                "Bucket realm2::bkt does not exist, or is destroyed.",
            ),
            (
                "Operation not permitted.",
                "Failed to read bucket realm2::bkt. Error: Operation not permitted.",
            ),
        ],
    )
    def test_other_answers_to_the_bucket_read_read_no_realm(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_spec,
        mock_version,
        error,
        message,
    ):
        module = _module(name="realm2::bkt", state="absent")
        blade = _array_as_seen_by("realm1")
        blade.get_buckets.side_effect = None
        blade.get_buckets.return_value = _refusal(error)

        _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        assert module.fail_json.call_args[1]["msg"] == message
        blade.get_realms.assert_not_called()
        _assert_no_policy_call(blade)


_LIST_OR_PATTERN = "the array reads a comma as a separator of names and * as a pattern"
_EMPTY = "it is empty"
_CONTROL = "it holds a control character"
# A name that no bucket can have, and why.
_NO_BUCKET_NAMES = [
    ("bkt,bkt2", _LIST_OR_PATTERN),
    ("bkt,", _LIST_OR_PATTERN),
    (",bkt", _LIST_OR_PATTERN),
    (" bkt , ", _LIST_OR_PATTERN),
    (",", _LIST_OR_PATTERN),
    ("realm1::bkt,", _LIST_OR_PATTERN),
    ("bk*", _LIST_OR_PATTERN),
    ("*", _LIST_OR_PATTERN),
    ("realm1::bk*", _LIST_OR_PATTERN),
    ("*::bkt", _LIST_OR_PATTERN),
    ("", _EMPTY),
    ("   ", _EMPTY),
    ("bkt\nbkt2", _CONTROL),
]
# A name that passes as a whole although its realm or its bucket is empty.
_NO_BUCKET_PARTS = [
    ("::bkt", "realm of name", "", _EMPTY),
    (" ::bkt", "realm of name", " ", _EMPTY),
    ("realm1::", "bucket of name", "", _EMPTY),
    ("realm1::  ", "bucket of name", "  ", _EMPTY),
]
# The four deletes: a rule or the whole policy, of either kind.
_DELETES = [
    {"state": "absent"},
    {"state": "absent", "rule": None},
    {"state": "absent", "policy_type": "cors"},
    {"state": "absent", "policy_type": "cors", "rule": None},
]
_DELETE_IDS = ["access_rule", "access_policy", "cors_rule", "cors_policy"]


def _no_name(option, value, reason):
    """The warning of the collection for a value that is no name."""
    return "{0} {1!r} is not the name of one object: {2}. Nothing was removed.".format(
        option, value, reason
    )


def _reading_array(buckets=(BUCKET,), fleet=("array1",)):
    """Build a mock blade whose bucket read takes names as the array does.

    The read takes a comma as the separator of a list of names, ignoring an
    empty entry, and * as a pattern; it ignores letter case and the blanks
    around a name and returns each bucket under its stored name. A name
    that matches nothing is answered 400 "Bucket does not exist.", an empty
    name with the answer for a missing parameter and a context that is not
    in the fleet with the answer for that. Each bucket has a rule in both
    of its policies.
    """
    blade = _blade(rule_exists=True)
    _wire_policy(
        blade, _CORS_RULES, rules=[_stored_cors_rule()], stored=_stored_cors_rule()
    )

    def get_buckets(names, **kwargs):
        context = kwargs.get("context_names")
        if context and context[0] not in fleet:
            return _refusal("Cannot find array in fleet")
        wanted = [name.strip().lower() for name in ",".join(names).split(",")]
        wanted = [name for name in wanted if name]
        if not wanted:
            return _refusal("Missing or invalid parameter.")
        items = [
            _bucket(bucket)
            for bucket in buckets
            if [name for name in wanted if fnmatch.fnmatchcase(bucket.lower(), name)]
        ]
        if not items:
            return _refusal("Bucket does not exist.")
        return _response(200, items)

    blade.get_buckets.side_effect = get_buckets
    return blade


@patch("plugins.modules.purefb_bucket_access.get_error_message", _error_text)
@patch("plugins.modules.purefb_bucket_access.LooseVersion", RealLooseVersion)
@patch("plugins.modules.purefb_bucket_access.HAS_PYPURECLIENT", True)
@patch("plugins.modules.purefb_bucket_access.get_rest_api_version", return_value="2.30")
@patch("plugins.modules.purefb_bucket_access.purefb_argument_spec", return_value={})
@patch("plugins.modules.purefb_bucket_access.get_system")
@patch("plugins.modules.purefb_bucket_access.AnsibleModule")
class TestAbsentNameOfNoBucket:
    """state absent reports no change for what cannot be there.

    No bucket has a name that is empty or holds a comma, * or a control
    character, and no rule has a name with one of these. A delete for such
    a name has nothing to delete: it ends with no change and one warning
    before the array is contacted, in check mode too. Every other state
    keeps its refusal.
    """

    def test_module_runs_with_the_name_helpers_of_the_collection(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        real_common = sys.modules["plugins.module_utils.common"]
        assert (
            sys.modules[MOD].absent_unless_one_object_name
            is real_common.absent_unless_one_object_name
        )

    @pytest.mark.parametrize("task", _DELETES, ids=_DELETE_IDS)
    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("name, reason", _NO_BUCKET_NAMES)
    def test_name_of_no_bucket_ends_the_delete_unchanged(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_spec,
        mock_version,
        name,
        reason,
        check_mode,
        task,
    ):
        module = _module(name=name, **task)
        module.check_mode = check_mode
        blade = _reading_array(buckets=(BUCKET, "bkt2", "realm1::bkt"))

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once_with(_no_name("name", name, reason))
        mock_get_system.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("task", _DELETES, ids=_DELETE_IDS)
    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("name, option, value, reason", _NO_BUCKET_PARTS)
    def test_realm_or_bucket_of_no_name_ends_the_delete_unchanged(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_spec,
        mock_version,
        name,
        option,
        value,
        reason,
        check_mode,
        task,
    ):
        module = _module(name=name, **task)
        module.check_mode = check_mode
        blade = _reading_array(buckets=(BUCKET, "realm1::bkt"))

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once_with(_no_name(option, value, reason))
        mock_get_system.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("policy_type", ["access", "cors"])
    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "rule, reason",
        [
            ("rule1,rule2", _LIST_OR_PATTERN),
            ("rule1,", _LIST_OR_PATTERN),
            (" ,rule1 ", _LIST_OR_PATTERN),
            ("rule*", _LIST_OR_PATTERN),
            ("*", _LIST_OR_PATTERN),
            ("rule1\nrule2", _CONTROL),
        ],
    )
    def test_rule_of_no_name_ends_the_delete_unchanged(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_spec,
        mock_version,
        rule,
        reason,
        check_mode,
        policy_type,
    ):
        module = _module(state="absent", rule=rule, policy_type=policy_type)
        module.check_mode = check_mode
        blade = _reading_array()

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        # the blanks around a rule name are not part of it
        module.warn.assert_called_once_with(_no_name("rule", rule.strip(), reason))
        mock_get_system.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("policy_type", ["access", "cors"])
    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("name", ["", "realm1::", "::bkt"])
    def test_present_sends_an_empty_name_to_the_array_as_before(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_spec,
        mock_version,
        name,
        check_mode,
        policy_type,
    ):
        module = _module(name=name, policy_type=policy_type)
        module.check_mode = check_mode
        blade = _reading_array()

        _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        module.warn.assert_not_called()
        blade.get_buckets.assert_called_once_with(names=[name], destroyed=False)
        _assert_no_policy_call(blade)

    @pytest.mark.parametrize("policy_type", ["access", "cors"])
    @pytest.mark.parametrize("rule", ["rule1,rule2", "rule*"])
    def test_present_sends_such_a_rule_to_the_array_as_before(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_spec,
        mock_version,
        rule,
        policy_type,
    ):
        module = _module(rule=rule, policy_type=policy_type)
        blade = _reading_array()
        kind = _ACCESS_RULES if policy_type == "access" else _CORS_RULES

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        module.warn.assert_not_called()
        assert _write_sequence(blade, kind) == [("post", rule)]

    @pytest.mark.parametrize("task", _DELETES, ids=_DELETE_IDS)
    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("name", ["nothere", "realm9::bkt"])
    def test_missing_bucket_is_unchanged_without_a_warning(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_spec,
        mock_version,
        name,
        check_mode,
        task,
    ):
        module = _module(name=name, **task)
        module.check_mode = check_mode
        blade = _reading_array()
        blade.get_realms.return_value = _refusal("Realm does not exist.")

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False
        _assert_no_policy_call(blade)

    @pytest.mark.parametrize(
        "task, kind",
        [({}, _ACCESS_RULES), ({"policy_type": "cors"}, _CORS_RULES)],
        ids=["access", "cors"],
    )
    @pytest.mark.parametrize("name", [" bkt ", "BKT", "Bkt  "])
    def test_rule_is_deleted_from_the_bucket_under_its_stored_name(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_spec,
        mock_version,
        name,
        task,
        kind,
    ):
        """Another letter case and blanks around the name are the same bucket."""
        module = _module(name=name, state="absent", **task)
        blade = _reading_array()

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        module.warn.assert_not_called()
        getattr(blade, kind["delete_rules"]).assert_called_once_with(
            bucket_names=[BUCKET], names=[RULE]
        )
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "task", _DELETES + [{}, {"policy_type": "cors"}], ids=_DELETE_IDS + ["a", "c"]
    )
    def test_context_that_is_not_in_the_fleet_fails(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_spec,
        mock_version,
        task,
        check_mode,
    ):
        module = _module(context="array9", **task)
        module.check_mode = check_mode
        blade = _reading_array()

        _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        module.fail_json.assert_called_once_with(
            msg="Array array9 named in context is not in the fleet. "
            "Error: Cannot find array in fleet"
        )
        module.exit_json.assert_not_called()
        _assert_no_policy_call(blade)

    @pytest.mark.parametrize("task", _DELETES, ids=_DELETE_IDS)
    def test_context_that_is_in_the_fleet_reaches_the_delete(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version, task
    ):
        module = _module(context="array1", **task)
        blade = _reading_array()

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        blade.get_buckets.assert_called_once_with(
            names=[BUCKET], destroyed=False, context_names=["array1"]
        )
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("context", ["", "array1"])
    @pytest.mark.parametrize("task", _DELETES, ids=_DELETE_IDS)
    def test_any_other_refused_bucket_read_is_still_a_failure(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_spec,
        mock_version,
        task,
        context,
    ):
        """What the array holds is not known, so the delete cannot say absent."""
        module = _module(context=context, **task)
        blade = _reading_array()
        blade.get_buckets.side_effect = None
        blade.get_buckets.return_value = _refusal("Operation not permitted.", 403)

        _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        assert module.fail_json.call_args[1]["msg"] == (
            "Failed to read bucket bkt. Error: Operation not permitted."
        )
        _assert_no_policy_call(blade)


_NO_RULE_VALUE = (
    "state is present but rule has no value: the name of the rule is required."
)


@patch("plugins.modules.purefb_bucket_access.LooseVersion", RealLooseVersion)
@patch("plugins.modules.purefb_bucket_access.HAS_PYPURECLIENT", True)
@patch("plugins.modules.purefb_bucket_access.get_rest_api_version", return_value="2.30")
@patch("plugins.modules.purefb_bucket_access.purefb_argument_spec", return_value={})
@patch("plugins.modules.purefb_bucket_access.get_system")
@patch("plugins.modules.purefb_bucket_access.AnsibleModule")
class TestRuleWithoutValue:
    """rule set to no value is not the name of a rule to create.

    A task that gives rule with no value passes the check for an option
    that state present requires. No rule is created under the name None:
    the task fails before the array is contacted. With state absent such a
    task names no rule and deletes the whole policy, as a task without rule.
    """

    @pytest.mark.parametrize("policy_type", ["access", "cors"])
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_present_fails_before_the_array_is_contacted(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_spec,
        mock_version,
        check_mode,
        policy_type,
    ):
        module = _module(rule=None, policy_type=policy_type)
        module.check_mode = check_mode
        blade = _blade(policy_exists=False)
        _wire_policy(
            blade, _CORS_RULES, policy_exists=False, stored=_stored_cors_rule()
        )

        _run(mock_ansible_module, mock_get_system, module, blade, "fail_json")

        module.fail_json.assert_called_once_with(msg=_NO_RULE_VALUE)
        module.warn.assert_not_called()
        mock_get_system.assert_not_called()
        assert blade.mock_calls == []

    def test_unsupported_effect_is_still_reported_first(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(rule=None, effect="deny")

        _run(mock_ansible_module, mock_get_system, module, _blade(), "fail_json")

        assert "only supports 'allow'" in module.fail_json.call_args[1]["msg"]

    def test_name_that_is_not_one_bucket_is_still_reported_first(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        module = _module(name="bk*", rule=None)

        _run(mock_ansible_module, mock_get_system, module, _blade(), "fail_json")

        assert module.fail_json.call_args[1]["msg"].startswith(
            "bk* is not the name of one bucket"
        )

    @pytest.mark.parametrize(
        "task, kind",
        [({}, _ACCESS_RULES), ({"policy_type": "cors"}, _CORS_RULES)],
        ids=["access", "cors"],
    )
    def test_absent_still_deletes_the_whole_policy(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version, task, kind
    ):
        module = _module(state="absent", rule=None, **task)
        blade = _blade(rule_exists=True)
        _wire_policy(blade, _CORS_RULES, rules=[_stored_cors_rule()])

        _run(mock_ansible_module, mock_get_system, module, blade, "exit_json")

        getattr(blade, kind["delete_policies"]).assert_called_once_with(
            bucket_names=[BUCKET]
        )
        module.exit_json.assert_called_once_with(changed=True)


def _request_contexts(blade):
    """The context of every request of a run, None for a request without one."""
    return [kwargs.get("context_names") for _name, _args, kwargs in blade.mock_calls]


# Tasks that between them send every request of the module, with the array
# they run against: (task, blade factory, settings of the blade).
_EVERY_REQUEST = [
    ({}, _blade, {"rule_exists": True}),
    ({}, _blade, {"policy_exists": False}),
    ({}, _blade, {"policy_exists": False, "post_status": 400}),
    ({}, _blade, {"rule_exists": True, "existing": "differs"}),
    ({"state": "absent"}, _blade, {"rule_exists": True}),
    ({"state": "absent", "rule": None}, _blade, {"rule_exists": True}),
    ({"policy_type": "cors"}, _cors_blade, {"policy_exists": False}),
    (
        {"policy_type": "cors"},
        _cors_blade,
        {"rule_exists": True, "existing": "differs"},
    ),
    ({"policy_type": "cors", "state": "absent"}, _cors_blade, {"rule_exists": True}),
    (
        {"policy_type": "cors", "state": "absent", "rule": None},
        _cors_blade,
        {"rule_exists": True},
    ),
    ({"state": "absent", "name": "realm1::nothere"}, None, {}),
]
_EVERY_REQUEST_IDS = [
    "access_unchanged",
    "access_new_policy",
    "access_refused_rule",
    "access_replace",
    "access_delete_rule",
    "access_delete_policy",
    "cors_new_policy",
    "cors_replace",
    "cors_delete_rule",
    "cors_delete_policy",
    "missing_bucket_of_a_realm",
]


def _every_request_blade(make_blade, settings):
    """Build the blade of one _EVERY_REQUEST task."""
    if make_blade is None:
        blade = _reading_array(fleet=("array1",))
        blade.get_realms.return_value = _refusal("Realm does not exist.")
        return blade
    settings = dict(settings)
    if settings.get("existing") == "differs":
        if make_blade is _blade:
            settings["existing"] = _stored_rule(resources=[BUCKET + "/old/*"])
        else:
            settings["existing"] = _stored_cors_rule(methods=["GET"])
    return make_blade(**settings)


@patch("plugins.modules.purefb_bucket_access.get_error_message", _error_text)
@patch("plugins.modules.purefb_bucket_access.LooseVersion", RealLooseVersion)
@patch("plugins.modules.purefb_bucket_access.HAS_PYPURECLIENT", True)
@patch("plugins.modules.purefb_bucket_access.get_rest_api_version", return_value="2.30")
@patch("plugins.modules.purefb_bucket_access.purefb_argument_spec", return_value={})
@patch("plugins.modules.purefb_bucket_access.get_system")
@patch("plugins.modules.purefb_bucket_access.AnsibleModule")
class TestEveryRequestOnTheArrayOfTheContext:
    """A task with a context sends every request to the array it names.

    A request without the context would go to the array that receives the
    request, where a bucket of the same name can exist. A task without a
    context sends none.
    """

    @pytest.mark.parametrize(
        "task, make_blade, settings", _EVERY_REQUEST, ids=_EVERY_REQUEST_IDS
    )
    def test_every_request_carries_the_context(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_spec,
        mock_version,
        task,
        make_blade,
        settings,
    ):
        module = _module(context="array1", **task)
        blade = _every_request_blade(make_blade, settings)
        mock_ansible_module.return_value = module
        mock_get_system.return_value = blade

        with pytest.raises(SystemExit):
            main()

        contexts = _request_contexts(blade)
        assert len(contexts) >= 2
        assert contexts == [["array1"]] * len(contexts)

    @pytest.mark.parametrize(
        "task, make_blade, settings", _EVERY_REQUEST, ids=_EVERY_REQUEST_IDS
    )
    def test_no_request_carries_a_context_without_one(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_spec,
        mock_version,
        task,
        make_blade,
        settings,
    ):
        module = _module(**task)
        blade = _every_request_blade(make_blade, settings)
        blade.get_fleets.return_value = _response(400)
        mock_ansible_module.return_value = module
        mock_get_system.return_value = blade

        with pytest.raises(SystemExit):
            main()

        contexts = _request_contexts(blade)
        assert len(contexts) >= 3
        assert contexts == [None] * len(contexts)

    def test_the_tasks_send_every_kind_of_request(
        self, mock_ansible_module, mock_get_system, mock_spec, mock_version
    ):
        """The tasks above leave no request of the module out."""
        sent = set()
        for task, make_blade, settings in _EVERY_REQUEST:
            module = _module(context="array1", **task)
            blade = _every_request_blade(make_blade, settings)
            mock_ansible_module.return_value = module
            mock_get_system.return_value = blade
            with pytest.raises(SystemExit):
                main()
            sent.update(name for name, _args, _kwargs in blade.mock_calls)

        assert sent == set(
            _POLICY_CALLS
            + ["get_buckets", "get_realms", "get_object_store_access_policy_actions"]
        )


_NO_FLEET = (
    "Array {0} named in context is not in the fleet. Error: Purity//FB on "
    "array array1 (REST API version {1}) has no fleets, which start with "
    "REST API version 2.17."
)


def _message_text(res):
    """Stand-in for get_error_message: the message of the answer, or the
    default for an answer that carries none."""
    text = _error_text(res)
    return text if isinstance(text, str) else "Unknown error"


def _run_at(task, make_blade, settings, context, api_version="2.16", check_mode=False):
    """Run one _EVERY_REQUEST task on array1 at a REST version.

    Returns the module and the blade. The name of the array is read with
    get_arrays(), which no other request of these runs uses.
    """
    module = _module(context=context, **task)
    module.check_mode = check_mode
    blade = _every_request_blade(make_blade, settings)
    blade.get_arrays.return_value = _response(200, [_bucket("array1")])
    with patch(MOD + ".AnsibleModule", return_value=module), patch(
        MOD + ".get_system", return_value=blade
    ), patch(MOD + ".purefb_argument_spec", return_value={}), patch(
        MOD + ".get_rest_api_version", return_value=api_version
    ), patch(
        MOD + ".LooseVersion", RealLooseVersion
    ), patch(
        MOD + ".HAS_PYPURECLIENT", True
    ), patch(
        MOD + ".get_error_message", _message_text
    ):
        with pytest.raises(SystemExit):
            main()
    return module, blade


class TestContextOnAnArrayWithoutFleets:
    """Below REST 2.17 an array has no fleets and no request carries a context.

    Every request of the task is carried out on the array that receives it.
    A context that names that array asks for just that. A context that names
    another array fails the task, whatever its state and in check mode,
    before the bucket is read and before anything is written.
    """

    def test_module_runs_with_the_check_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        assert (
            sys.modules[MOD].fail_if_context_without_fleet
            is real_common.fail_if_context_without_fleet
        )

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("api_version", ["2.12", "2.15", "2.16"])
    @pytest.mark.parametrize("context", ["array2", "array1,array2", "fleet1"])
    @pytest.mark.parametrize(
        "task, make_blade, settings", _EVERY_REQUEST, ids=_EVERY_REQUEST_IDS
    )
    def test_context_that_names_another_array_fails_before_any_request(
        self, task, make_blade, settings, context, api_version, check_mode
    ):
        module, blade = _run_at(
            task, make_blade, settings, context, api_version, check_mode
        )
        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg=_NO_FLEET.format(context, api_version)
        )
        # the bucket was not read: only the name of the array
        assert blade.mock_calls == [call.get_arrays()]

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("context", ["array1", "ARRAY1", " array1 "])
    @pytest.mark.parametrize(
        "task, make_blade, settings", _EVERY_REQUEST, ids=_EVERY_REQUEST_IDS
    )
    def test_context_that_names_the_array_itself_is_carried_out_on_it(
        self, task, make_blade, settings, context, check_mode
    ):
        """What the same task sends without a context, after one read of
        the name of the array."""
        module, blade = _run_at(
            task, make_blade, settings, context, check_mode=check_mode
        )
        plain, twin = _run_at(task, make_blade, settings, "", check_mode=check_mode)
        assert module.exit_json.call_args == plain.exit_json.call_args
        assert module.fail_json.call_args == plain.fail_json.call_args
        assert blade.mock_calls == [call.get_arrays()] + twin.mock_calls
        assert len(twin.mock_calls) >= 1
        assert twin.get_arrays.call_count == 0
        assert set(_request_contexts(blade)) == {None}

    @pytest.mark.parametrize("api_version", ["2.12", "2.16", "2.17", "2.30"])
    @pytest.mark.parametrize(
        "task, make_blade, settings", _EVERY_REQUEST, ids=_EVERY_REQUEST_IDS
    )
    def test_task_without_a_context_does_not_read_the_name_of_the_array(
        self, task, make_blade, settings, api_version
    ):
        module, blade = _run_at(task, make_blade, settings, "", api_version)
        assert blade.get_arrays.call_count == 0
        assert set(_request_contexts(blade)) == {None}

    @pytest.mark.parametrize("api_version", ["2.17", "2.24", "2.30"])
    @pytest.mark.parametrize(
        "task, make_blade, settings", _EVERY_REQUEST, ids=_EVERY_REQUEST_IDS
    )
    def test_array_with_fleets_is_left_to_answer_for_the_context(
        self, task, make_blade, settings, api_version
    ):
        """Unchanged: from REST 2.17 every request carries the context and
        the name of the array is not read for it."""
        module, blade = _run_at(task, make_blade, settings, "array1", api_version)
        assert blade.get_arrays.call_count == 0
        contexts = _request_contexts(blade)
        assert len(contexts) >= 1
        assert contexts == [["array1"]] * len(contexts)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("state", ["present", "absent"])
    @pytest.mark.parametrize(
        "answer, detail",
        [
            (_refusal("Operation not permitted.", 403), "Operation not permitted."),
            (_response(200, []), "The array returned no name."),
        ],
        ids=["refused", "empty"],
    )
    def test_name_of_the_array_that_cannot_be_read_fails_the_task(
        self, answer, detail, state, check_mode
    ):
        module = _module(context="array2", state=state)
        module.check_mode = check_mode
        blade = _blade(rule_exists=True)
        blade.get_arrays.return_value = answer
        with patch(MOD + ".AnsibleModule", return_value=module), patch(
            MOD + ".get_system", return_value=blade
        ), patch(MOD + ".purefb_argument_spec", return_value={}), patch(
            MOD + ".get_rest_api_version", return_value="2.16"
        ), patch(
            MOD + ".LooseVersion", RealLooseVersion
        ), patch(
            MOD + ".HAS_PYPURECLIENT", True
        ):
            with pytest.raises(SystemExit):
                main()
        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg="Failed to read the name of the array, which context array2 is "
            "compared with. Error: " + detail
        )
        assert blade.mock_calls == [call.get_arrays()]

    @pytest.mark.parametrize("context", ["array2", "array1"])
    def test_array_below_the_first_supported_version_is_still_refused(self, context):
        """A context that names another array is settled first; the array
        itself is refused for its REST version as before."""
        module, blade = _run_at({}, _blade, {"rule_exists": True}, context, "2.11")
        if context == "array2":
            expected = _NO_FLEET.format(context, "2.11")
        else:
            expected = "Minimum FlashBlade REST version required: 2.12"
        module.fail_json.assert_called_once_with(msg=expected)
        assert blade.mock_calls == [call.get_arrays()]

    @pytest.mark.parametrize("state", ["present", "absent"])
    def test_name_that_is_no_bucket_is_settled_before_the_context(self, state):
        """Unchanged: what the name of the task alone decides comes before
        the array is contacted."""
        module = _module(context="array2", state=state, name="bk*")
        blade = _blade(rule_exists=True)
        with patch(MOD + ".AnsibleModule", return_value=module), patch(
            MOD + ".get_system", return_value=blade
        ) as get_system, patch(MOD + ".purefb_argument_spec", return_value={}), patch(
            MOD + ".get_rest_api_version", return_value="2.16"
        ), patch(
            MOD + ".LooseVersion", RealLooseVersion
        ), patch(
            MOD + ".HAS_PYPURECLIENT", True
        ):
            with pytest.raises(SystemExit):
                main()
        get_system.assert_not_called()
        assert blade.mock_calls == []
