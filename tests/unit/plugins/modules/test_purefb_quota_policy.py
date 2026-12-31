# Copyright: (c) 2026, Everpure Ansible Team <pure-ansible-team@everpuredata.com>
# GNU General Public License v3.0+ (see COPYING.GPLv3 or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Unit tests for purefb_quota_policy module."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import importlib
import re
import sys
import multiprocessing
import ctypes
from contextlib import ExitStack, contextmanager
from fnmatch import fnmatchcase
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

from plugins.modules.purefb_quota_policy import (
    main,
    _context_kwargs,
    _match_rule,
    _normalise_rules,
    _resolve_rename,
)

MODULE = "plugins.modules.purefb_quota_policy"
GIB = 1073741824
# Messages of the array, as Purity//FB 4.8.8 sends them
NO_POLICY = "User Group quota policy does not exist."
NO_NAME = "Missing or invalid parameter."
NO_ARRAY = "Cannot find array in fleet"
NOT_PERMITTED = "Operation not permitted."


def _base_params(**overrides):
    params = {
        "name": "qp1",
        "state": "present",
        "enabled": None,
        "rename": None,
        "import_from": None,
        "rules": None,
        "file_systems": None,
        "ignore_usage": False,
        "delete_existing_quotas": False,
        "context": "",
    }
    params.update(overrides)
    return params


def _rule_param(rule_type, quota_limit, enforced=True, notifications="account", **subj):
    rule = {
        "type": rule_type,
        "id": None,
        "name": None,
        "sid": None,
        "quota_limit": quota_limit,
        "enforced": enforced,
        "notifications": notifications,
    }
    rule.update(subj)
    return rule


def _module(params, check_mode=False):
    module = Mock()
    module.exit_json = Mock(side_effect=SystemExit)
    module.fail_json = Mock(side_effect=SystemExit)
    module.warn = Mock()
    module.params = params
    module.check_mode = check_mode
    return module


def _response(status=200, items=None, message=None):
    """An answer of the SDK; message is the text of the array's refusal."""
    res = Mock()
    res.status_code = status
    res.items = items if items is not None else []
    res.errors = []
    if message is not None:
        error = Mock()
        error.message = message
        res.errors = [error]
    return res


def _no_policy():
    """The answer of the array to the read of a policy that does not exist."""
    return _response(400, message=NO_POLICY)


def _array_rule(
    rule_name, quota_type, quota_limit, enforced=True, notifications="Account", **subj
):
    rule = Mock()
    rule.name = rule_name
    rule.id = rule_name + "-id"
    rule.quota_type = quota_type
    rule.quota_limit = quota_limit
    rule.enforced = enforced
    rule.notifications = notifications
    if subj:
        subject = Mock(spec=["id", "name", "sid"])
        subject.id = subj.get("id")
        subject.name = subj.get("name")
        subject.sid = subj.get("sid")
        rule.subject = subject
    else:
        rule.subject = None
    return rule


def _array_policy(name="qp1", enabled=True):
    policy = Mock()
    policy.name = name
    policy.id = name + "-id"
    policy.enabled = enabled
    return policy


def _member(fs_name):
    item = Mock()
    item.member = Mock()
    item.member.name = fs_name
    return item


def _attached(policy_name):
    item = Mock()
    item.policy = Mock()
    item.policy.name = policy_name
    return item


WRITE_METHODS = (
    "post_user_group_quota_policies",
    "patch_user_group_quota_policies",
    "delete_user_group_quota_policies",
    "post_user_group_quota_policies_rules",
    "patch_user_group_quota_policies_rules",
    "delete_user_group_quota_policies_rules",
    "post_user_group_quota_policies_file_systems",
    "delete_user_group_quota_policies_file_systems",
)


def _blade(policy=None, rules=None, members=None, attached=None):
    blade = Mock()
    blade.get_versions.return_value.items = ["2.25"]
    blade.get_fleets.return_value = _response(200, [])
    blade.get_user_group_quota_policies.return_value = (
        _response(200, [policy]) if policy else _no_policy()
    )
    blade.get_user_group_quota_policies_rules.return_value = _response(
        200, list(rules or [])
    )
    blade.get_user_group_quota_policies_members.return_value = _response(
        200, [_member(name) for name in members or []]
    )
    blade.get_file_systems_user_group_quota_policies.return_value = _response(
        200, [_attached(attached)] if attached else []
    )
    for method in WRITE_METHODS:
        getattr(blade, method).return_value = _response(200)
    return blade


class _Body:
    """Stands in for an SDK request model and keeps the fields it was given."""

    def __init__(self, **fields):
        self.__dict__.update(fields)


def _realm(name):
    return name.rpartition("::")[0]


def _by_name(blade, *policies, fold=False):
    """Make the policy endpoints behave as the array does; return its policies.

    A policy is found by its full name only. A PATCH that carries a name
    renames the policy: a new name without a realm keeps a realm policy in
    its realm, a name in another realm or a name that is taken is refused.
    A POST adds the named policy. A PATCH only takes effect when the request
    body is a _Body.

    With fold, names are matched without regard to case, as the array does,
    and kept in the case they were given. The realm of a new name has to be
    spelled as the realm in the name the request addresses the policy by,
    and a policy cannot be renamed to its own name in another case: that
    name is taken. The returned policies are then keyed by their lower-case
    names.
    """
    key = str.lower if fold else str
    known = dict((key(policy.name), policy) for policy in policies)

    def get_policies(**kwargs):
        policy = known.get(key(kwargs["names"][0]))
        return _response(200, [policy]) if policy else _no_policy()

    def patch_policies(**kwargs):
        asked = kwargs["names"][0]
        policy = known.get(key(asked))
        if policy is None:
            return _response(400)
        body = kwargs["policy"]
        new_name = getattr(body, "name", None)
        if isinstance(new_name, str):
            if "::" not in new_name and _realm(policy.name):
                new_name = "{0}::{1}".format(_realm(asked), new_name)
            if _realm(new_name) != _realm(asked) or key(new_name) in known:
                return _response(400)
            del known[key(policy.name)]
            if _realm(policy.name):
                # the realm is a reference and keeps its own spelling
                new_name = "{0}::{1}".format(
                    _realm(policy.name), new_name.rpartition("::")[2]
                )
            policy.name = new_name
            known[key(new_name)] = policy
        if isinstance(getattr(body, "enabled", None), bool):
            policy.enabled = body.enabled
        return _response(200, [policy])

    def post_policies(**kwargs):
        name = kwargs["names"][0]
        if key(name) in known:
            return _response(400)
        known[key(name)] = _array_policy(name)
        return _response(200, [known[key(name)]])

    blade.get_user_group_quota_policies.side_effect = get_policies
    blade.patch_user_group_quota_policies.side_effect = patch_policies
    blade.post_user_group_quota_policies.side_effect = post_policies
    return known


def _reference(ref_id, name):
    """A reference as the array lists it: an id and a name."""
    reference = Mock(spec=["id", "name"])
    reference.id = ref_id
    reference.name = name
    return reference


def _policy_rule(policy, uid, quota_limit, listed_as=None):
    """A user rule of policy.

    listed_as is the policy name the array lists the rule under when that is
    not the full name of the policy.
    """
    rule = _array_rule((listed_as or policy.name) + ".1", "user", quota_limit, id=uid)
    rule.id = "{0}-rule-{1}".format(policy.id, uid)
    rule.policy = _reference(policy.id, listed_as) if listed_as else policy
    return rule


def _rules_by_policy(blade, rules):
    """Answer the rules GET for a policy.id or a policy.name filter."""

    def get_rules(**kwargs):
        field, value = re.match(r"policy\.(id|name)='(.*)'$", kwargs["filter"]).groups()
        return _response(
            200, [rule for rule in rules if getattr(rule.policy, field) == value]
        )

    blade.get_user_group_quota_policies_rules.side_effect = get_rules


def _attachment(policy, member_id, member_name, listed_as=None):
    """An attachment of policy to a file system.

    member_name is the file system name the array lists and listed_as the
    policy name it lists when that is not the full name of the policy.
    """
    item = Mock(spec=["policy", "member"])
    item.policy = _reference(policy.id, listed_as) if listed_as else policy
    item.member = _reference(member_id, member_name)
    return item


def _attachments(blade, records):
    """Answer both attachment GETs by the ids and the names the array lists."""

    def get_members(**kwargs):
        found = list(records)
        for key, side, part in (
            ("policy_ids", "policy", "id"),
            ("policy_names", "policy", "name"),
            ("member_ids", "member", "id"),
            ("member_names", "member", "name"),
        ):
            if key in kwargs:
                found = [
                    record
                    for record in found
                    if getattr(getattr(record, side), part) in kwargs[key]
                ]
        return _response(200, found)

    blade.get_user_group_quota_policies_members.side_effect = get_members
    blade.get_file_systems_user_group_quota_policies.side_effect = get_members


def _assert_no_writes(blade):
    for method in WRITE_METHODS:
        getattr(blade, method).assert_not_called()


def _as_the_array_reads(blade, *policies):
    """Answer the read of policies by name the way the array reads a name.

    A comma separates names, an empty entry is dropped, * makes a pattern,
    and neither letter case nor white space around a name matters. A name
    that names nothing is answered with a refusal.
    """

    def get_policies(**kwargs):
        parts = [part.strip() for part in kwargs["names"][0].split(",")]
        parts = [part for part in parts if part]
        if not parts:
            return _response(400, message=NO_NAME)
        found = []
        for part in parts:
            hits = [
                policy
                for policy in policies
                if fnmatchcase(policy.name.lower(), part.lower())
            ]
            if not hits:
                return _no_policy()
            found.extend(hit for hit in hits if hit not in found)
        return _response(200, found)

    blade.get_user_group_quota_policies.side_effect = get_policies


def _error_message(patched_in):
    """What get_error_message of module_utils.common returns for an answer.

    An answer that carries no message of its own gets the text a test
    patched in for every answer, if it did.
    """

    def error_message(res, default="Unknown error"):
        for error in getattr(res, "errors", None) or []:
            if isinstance(getattr(error, "message", None), str):
                return error.message
        text = patched_in(res)
        return text if isinstance(text, str) else default

    return error_message


@contextmanager
def _patched(module, blade, api_too_old=False, has_sdk=True):
    common = importlib.import_module("plugins.module_utils.common")
    patched_in = getattr(sys.modules[MODULE], "get_error_message")
    with patch(MODULE + ".AnsibleModule", return_value=module) as ansible_module, patch(
        MODULE + ".get_system", return_value=blade
    ) as get_system, patch(MODULE + ".LooseVersion") as loose_version, patch(
        MODULE + ".HAS_PYPURECLIENT", has_sdk
    ), patch(
        MODULE + ".get_error_message", _error_message(patched_in)
    ), patch(
        MODULE + ".context_not_in_fleet", common.context_not_in_fleet
    ):
        loose_version.return_value.__gt__ = Mock(return_value=api_too_old)
        yield {"AnsibleModule": ansible_module, "get_system": get_system}


def _run(module, blade, **kwargs):
    """Run main(); returns the stand-ins for AnsibleModule and get_system."""
    with _patched(module, blade, **kwargs) as stand_ins:
        try:
            main()
        except SystemExit:
            pass
    return stand_ins


def _unchanged(module, warnings=0):
    """The task ended ok and unchanged; returns the text of its warning."""
    module.fail_json.assert_not_called()
    module.exit_json.assert_called_once_with(changed=False)
    assert module.warn.call_count == warnings
    return module.warn.call_args[0][0] if warnings else None


def _failure(module):
    """The message of the one and only fail_json; nothing may exit after it."""
    module.fail_json.assert_called_once()
    module.exit_json.assert_not_called()
    return module.fail_json.call_args[1]["msg"]


class TestPurefbQuotaPolicyHelpers:
    """Helper-function unit tests"""

    def test_context_kwargs_returns_empty_without_context(self):
        module = Mock()
        module.params = {"context": ""}
        assert _context_kwargs(module) == {}

    def test_context_kwargs_returns_kwargs_when_set(self):
        module = Mock()
        module.params = {"context": "peer1"}
        assert _context_kwargs(module) == {"context_names": ["peer1"]}

    def test_normalise_rules_none_when_omitted(self):
        module = _module(_base_params())
        assert _normalise_rules(module) is None

    def test_normalise_rules_converts_sizes_and_notifications(self):
        module = _module(
            _base_params(
                rules=[
                    _rule_param("user", "10G", id=1001),
                    _rule_param("group", "512M", notifications="none", name="devs"),
                    _rule_param("user-default", "1G", enforced=False),
                ]
            )
        )
        rules = _normalise_rules(module)
        assert rules[0] == {
            "type": "user",
            "field": "id",
            "value": 1001,
            "quota_limit": 10 * GIB,
            "enforced": True,
            "notifications": "Account",
        }
        assert rules[1]["field"] == "name"
        assert rules[1]["value"] == "devs"
        assert rules[1]["quota_limit"] == 512 * 1048576
        assert rules[1]["notifications"] == "None"
        assert rules[2]["field"] is None
        assert rules[2]["enforced"] is False

    def test_normalise_rules_rejects_default_type_with_subject(self):
        module = _module(_base_params(rules=[_rule_param("user-default", "1G", id=5)]))
        try:
            _normalise_rules(module)
        except SystemExit:
            pass
        assert "does not take a subject" in module.fail_json.call_args[1]["msg"]

    def test_normalise_rules_rejects_missing_subject(self):
        module = _module(_base_params(rules=[_rule_param("user", "1G")]))
        try:
            _normalise_rules(module)
        except SystemExit:
            pass
        assert "exactly one of" in module.fail_json.call_args[1]["msg"]

    def test_normalise_rules_rejects_group_sid(self):
        module = _module(
            _base_params(rules=[_rule_param("group", "1G", sid="S-1-5-21-1-2-3-500")])
        )
        try:
            _normalise_rules(module)
        except SystemExit:
            pass
        assert "SID based rules" in module.fail_json.call_args[1]["msg"]

    def test_normalise_rules_rejects_zero_limit(self):
        module = _module(_base_params(rules=[_rule_param("user", "0", id=1)]))
        try:
            _normalise_rules(module)
        except SystemExit:
            pass
        assert "greater than zero" in module.fail_json.call_args[1]["msg"]

    def test_normalise_rules_rejects_bad_size(self):
        module = _module(_base_params(rules=[_rule_param("user", "lots", id=1)]))
        try:
            _normalise_rules(module)
        except SystemExit:
            pass
        assert "Invalid quota_limit" in module.fail_json.call_args[1]["msg"]

    def test_normalise_rules_rejects_duplicate_subject(self):
        module = _module(
            _base_params(
                rules=[_rule_param("user", "1G", id=1), _rule_param("user", "2G", id=1)]
            )
        )
        try:
            _normalise_rules(module)
        except SystemExit:
            pass
        assert "Duplicate rule" in module.fail_json.call_args[1]["msg"]

    def test_match_rule_by_subject_and_default(self):
        by_id = _array_rule("qp1.1", "user", GIB, id=1001)
        by_name = _array_rule("qp1.2", "group", GIB, name="devs")
        default = _array_rule("qp1.3", "user-default", GIB)
        current = [by_id, by_name, default]
        assert (
            _match_rule({"type": "user", "field": "id", "value": 1001}, current)
            is by_id
        )
        assert (
            _match_rule({"type": "group", "field": "name", "value": "devs"}, current)
            is by_name
        )
        assert (
            _match_rule({"type": "user-default", "field": None, "value": None}, current)
            is default
        )
        assert (
            _match_rule({"type": "group", "field": "id", "value": 1001}, current)
            is None
        )


class TestPurefbQuotaPolicyMain:
    """main() flows"""

    def test_main_fails_on_unsupported_api_version(self):
        module = _module(_base_params())
        blade = _blade()
        _run(module, blade, api_too_old=True)
        module.fail_json.assert_called_once()
        assert "REST version not supported" in module.fail_json.call_args[1]["msg"]
        _assert_no_writes(blade)

    def test_main_fails_without_sdk(self):
        module = _module(_base_params())
        _run(module, _blade(), has_sdk=False)
        module.fail_json.assert_called_once()
        assert "py-pure-client" in module.fail_json.call_args[1]["msg"]

    def test_main_rejects_invalid_rules_before_any_write(self):
        module = _module(_base_params(rules=[_rule_param("user", "1G")]))
        blade = _blade()
        _run(module, blade)
        module.fail_json.assert_called_once()
        _assert_no_writes(blade)

    def test_main_creates_policy_with_rules_and_attachment(self):
        module = _module(
            _base_params(
                enabled=True,
                rules=[
                    _rule_param("user", "10G", id=1001),
                    _rule_param("group", "20G", id=1001, notifications="none"),
                ],
                file_systems=["fs1"],
            )
        )
        blade = _blade()
        with patch(MODULE + ".UserGroupQuotaPolicyPost") as policy_post, patch(
            MODULE + ".UserGroupQuotaPolicyRulePost"
        ) as rule_post, patch(MODULE + ".UserGroupQuotaSubject") as subject:
            _run(module, blade)
        policy_post.assert_called_once_with(enabled=True)
        blade.post_user_group_quota_policies.assert_called_once()
        post_kwargs = blade.post_user_group_quota_policies.call_args[1]
        assert post_kwargs["names"] == ["qp1"]
        assert "file_system_names" not in post_kwargs
        assert blade.post_user_group_quota_policies_rules.call_count == 2
        rule_kwargs = [call[1] for call in rule_post.call_args_list]
        assert rule_kwargs[0]["quota_type"] == "user"
        assert rule_kwargs[0]["quota_limit"] == 10 * GIB
        assert rule_kwargs[0]["notifications"] == "Account"
        assert rule_kwargs[1]["quota_type"] == "group"
        assert rule_kwargs[1]["notifications"] == "None"
        subject.assert_any_call(id=1001)
        for call in blade.post_user_group_quota_policies_rules.call_args_list:
            assert call[1]["policy_names"] == ["qp1"]
            assert call[1]["ignore_usage"] is True
        blade.post_user_group_quota_policies_file_systems.assert_called_once_with(
            policy_names=["qp1"], member_names=["fs1"]
        )
        assert module.exit_json.call_args[1]["changed"] is True

    def test_main_create_with_import_from_passes_file_system_names(self):
        module = _module(_base_params(import_from="home"))
        blade = _blade()
        _run(module, blade)
        post_kwargs = blade.post_user_group_quota_policies.call_args[1]
        assert post_kwargs["file_system_names"] == ["home"]
        blade.post_user_group_quota_policies_rules.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_main_create_passes_context(self):
        module = _module(_base_params(context="peer1"))
        blade = _blade()
        _run(module, blade)
        assert blade.post_user_group_quota_policies.call_args[1]["context_names"] == [
            "peer1"
        ]

    def test_main_create_check_mode_skips_writes(self):
        module = _module(
            _base_params(rules=[_rule_param("user", "1G", id=1)], file_systems=["fs1"]),
            check_mode=True,
        )
        blade = _blade()
        _run(module, blade)
        _assert_no_writes(blade)
        assert module.exit_json.call_args[1]["changed"] is True

    def test_main_create_fails_on_api_error(self):
        module = _module(_base_params())
        blade = _blade()
        blade.post_user_group_quota_policies.return_value = _response(400)
        _run(module, blade)
        module.fail_json.assert_called_once()
        assert "Failed to create quota policy" in module.fail_json.call_args[1]["msg"]

    def test_main_rule_post_error_surfaces_array_message(self):
        module = _module(_base_params(rules=[_rule_param("user", "1G", id=1)]))
        blade = _blade()
        error = Mock()
        error.message = "current usage exceeds the quota limit"
        failed = _response(400)
        failed.errors = [error]
        blade.post_user_group_quota_policies_rules.return_value = failed
        with patch(MODULE + ".get_error_message", return_value=error.message):
            _run(module, blade)
        msg = module.fail_json.call_args[1]["msg"]
        assert "Failed to add user id 1 rule to quota policy qp1" in msg
        assert "exceeds the quota limit" in msg
        # rule writes always send ignore_usage, so no hint is appended
        assert "ignore_usage=true" not in msg

    def test_main_create_attach_refusal_reports_policy_created(self):
        module = _module(_base_params(file_systems=["fs1"]))
        blade = _blade()
        blade.post_user_group_quota_policies_file_systems.return_value = _response(400)
        with patch(MODULE + ".get_error_message", return_value="refused"):
            _run(module, blade)
        blade.post_user_group_quota_policies.assert_called_once()
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "Failed to attach quota policy qp1 to file system fs1" in msg
        assert msg.endswith(
            "refused The policy was created; fix the attachment and re-run."
        )

    def test_main_create_attach_refusal_keeps_hint_before_created_note(self):
        module = _module(_base_params(file_systems=["fs1"]))
        blade = _blade()
        blade.post_user_group_quota_policies_file_systems.return_value = _response(400)
        message = "Filesystem already has quotas configured from purequota"
        with patch(MODULE + ".get_error_message", return_value=message):
            _run(module, blade)
        msg = module.fail_json.call_args[1]["msg"]
        assert "delete_existing_quotas=true" in msg
        assert msg.index("delete_existing_quotas=true") < msg.index(
            "The policy was created"
        )

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_main_create_claimed_file_system_fails_before_the_create(self, check_mode):
        """A file system that has another quota policy cannot take the new
        one: found before the policy is created, in check mode as well."""
        module = _module(_base_params(file_systems=["fs1"]), check_mode)
        blade = _blade(attached="other")
        _run(module, blade)
        assert _failure(module) == (
            "File system fs1 is already attached to quota policy other; a "
            "file system can have only one quota policy."
        )
        _assert_no_writes(blade)

    def test_main_create_rule_refusal_reports_policy_created(self):
        module = _module(_base_params(rules=[_rule_param("user", "1G", id=1)]))
        blade = _blade()
        blade.post_user_group_quota_policies_rules.return_value = _response(400)
        with patch(MODULE + ".get_error_message", return_value="refused"):
            _run(module, blade)
        blade.post_user_group_quota_policies.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "Failed to add user id 1 rule to quota policy qp1" in msg
        assert msg.endswith("refused The policy was created; fix rules and re-run.")

    def test_main_update_attach_refusal_has_no_created_note(self):
        module = _module(_base_params(file_systems=["fs1"]))
        blade = _blade(policy=_array_policy())
        blade.post_user_group_quota_policies_file_systems.return_value = _response(400)
        with patch(MODULE + ".get_error_message", return_value="refused"):
            _run(module, blade)
        blade.post_user_group_quota_policies.assert_not_called()
        msg = module.fail_json.call_args[1]["msg"]
        assert "The policy was created" not in msg
        assert msg.endswith("refused")

    def test_main_idempotent_rerun_makes_no_writes(self):
        module = _module(
            _base_params(
                enabled=True,
                rules=[
                    _rule_param("user", "10G", id=1001),
                    _rule_param("group", "20G", name="devs", notifications="none"),
                    _rule_param("user-default", "1G"),
                ],
                file_systems=["fs1"],
            )
        )
        blade = _blade(
            policy=_array_policy(enabled=True),
            rules=[
                _array_rule("qp1.1", "user", 10 * GIB, id=1001, name=""),
                _array_rule(
                    "qp1.2", "group", 20 * GIB, notifications="None", name="devs"
                ),
                _array_rule("qp1.3", "user-default", GIB),
            ],
            members=["fs1"],
        )
        _run(module, blade)
        _assert_no_writes(blade)
        assert module.exit_json.call_args[1]["changed"] is False
        facts = module.exit_json.call_args[1]["policy"]
        assert facts["name"] == "qp1"
        assert facts["file_systems"] == ["fs1"]
        assert facts["rules"][1]["notifications"] == "none"
        assert facts["rules"][0]["subject"]["id"] == 1001

    def test_main_update_enabled_patches_policy(self):
        module = _module(_base_params(enabled=False))
        blade = _blade(policy=_array_policy(enabled=True))
        with patch(MODULE + ".UserGroupQuotaPolicy") as policy_model:
            _run(module, blade)
        policy_model.assert_called_once_with(enabled=False)
        blade.patch_user_group_quota_policies.assert_called_once()
        kwargs = blade.patch_user_group_quota_policies.call_args[1]
        assert kwargs["names"] == ["qp1"]
        # the array refuses enable/disable without the flag, so it is always sent
        assert kwargs["ignore_usage"] is True
        assert module.exit_json.call_args[1]["changed"] is True

    def test_main_update_rule_limit_patches_rule_by_id(self):
        module = _module(_base_params(rules=[_rule_param("user", "15G", id=1001)]))
        blade = _blade(
            policy=_array_policy(),
            rules=[_array_rule("qp1.1", "user", 10 * GIB, id=1001)],
        )
        with patch(MODULE + ".UserGroupQuotaPolicyRulePatch") as rule_patch:
            _run(module, blade)
        # both patchable fields are always sent (the array resets an omitted one)
        rule_patch.assert_called_once_with(
            quota_limit=15 * GIB, notifications="Account"
        )
        blade.patch_user_group_quota_policies_rules.assert_called_once()
        kwargs = blade.patch_user_group_quota_policies_rules.call_args[1]
        assert kwargs["ids"] == ["qp1.1-id"]
        assert kwargs["ignore_usage"] is True
        blade.post_user_group_quota_policies_rules.assert_not_called()
        blade.delete_user_group_quota_policies_rules.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_main_update_rule_notifications_patches_with_ignore_usage(self):
        module = _module(
            _base_params(
                rules=[_rule_param("user", "10G", id=1001, notifications="none")],
                ignore_usage=True,
            )
        )
        blade = _blade(
            policy=_array_policy(),
            rules=[_array_rule("qp1.1", "user", 10 * GIB, id=1001)],
        )
        with patch(MODULE + ".UserGroupQuotaPolicyRulePatch") as rule_patch:
            _run(module, blade)
        rule_patch.assert_called_once_with(quota_limit=10 * GIB, notifications="None")
        kwargs = blade.patch_user_group_quota_policies_rules.call_args[1]
        assert kwargs["ignore_usage"] is True

    def test_main_update_enforced_change_replaces_rule(self):
        module = _module(
            _base_params(rules=[_rule_param("user", "10G", id=1001, enforced=False)])
        )
        blade = _blade(
            policy=_array_policy(),
            rules=[_array_rule("qp1.1", "user", 10 * GIB, id=1001, enforced=True)],
        )
        with patch(MODULE + ".UserGroupQuotaPolicyRulePost") as rule_post:
            _run(module, blade)
        blade.delete_user_group_quota_policies_rules.assert_called_once_with(
            ids=["qp1.1-id"], policy_names=["qp1"]
        )
        blade.post_user_group_quota_policies_rules.assert_called_once()
        assert rule_post.call_args[1]["enforced"] is False
        blade.patch_user_group_quota_policies_rules.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_main_update_deletes_unlisted_rule(self):
        module = _module(_base_params(rules=[_rule_param("user", "10G", id=1001)]))
        blade = _blade(
            policy=_array_policy(),
            rules=[
                _array_rule("qp1.1", "user", 10 * GIB, id=1001),
                _array_rule("qp1.2", "group", 10 * GIB, id=2001),
            ],
        )
        _run(module, blade)
        blade.delete_user_group_quota_policies_rules.assert_called_once_with(
            ids=["qp1.2-id"], policy_names=["qp1"]
        )
        blade.post_user_group_quota_policies_rules.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_main_update_rules_omitted_leaves_rules_alone(self):
        module = _module(_base_params())
        blade = _blade(
            policy=_array_policy(),
            rules=[_array_rule("qp1.1", "user", 10 * GIB, id=1001)],
        )
        _run(module, blade)
        _assert_no_writes(blade)
        assert module.exit_json.call_args[1]["changed"] is False

    def test_main_update_rules_check_mode_reports_without_writes(self):
        module = _module(
            _base_params(rules=[_rule_param("user", "15G", id=1001)]), check_mode=True
        )
        blade = _blade(
            policy=_array_policy(),
            rules=[_array_rule("qp1.1", "user", 10 * GIB, id=1001)],
        )
        _run(module, blade)
        _assert_no_writes(blade)
        assert module.exit_json.call_args[1]["changed"] is True

    def test_main_update_fails_when_rules_get_errors(self):
        module = _module(_base_params(rules=[_rule_param("user", "15G", id=1001)]))
        blade = _blade(policy=_array_policy())
        blade.get_user_group_quota_policies_rules.return_value = _response(400)
        _run(module, blade)
        module.fail_json.assert_called_once()
        assert "Failed to get rules" in module.fail_json.call_args[1]["msg"]
        _assert_no_writes(blade)

    def test_main_attaches_missing_file_system(self):
        module = _module(_base_params(file_systems=["fs1", "fs2"]))
        blade = _blade(policy=_array_policy(), members=["fs1"])
        _run(module, blade)
        blade.post_user_group_quota_policies_file_systems.assert_called_once_with(
            policy_names=["qp1"], member_names=["fs2"]
        )
        blade.delete_user_group_quota_policies_file_systems.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_main_attach_passes_usage_and_delete_existing_flags(self):
        module = _module(
            _base_params(
                file_systems=["fs1"], ignore_usage=True, delete_existing_quotas=True
            )
        )
        blade = _blade(policy=_array_policy())
        _run(module, blade)
        kwargs = blade.post_user_group_quota_policies_file_systems.call_args[1]
        assert kwargs["ignore_usage"] is True
        assert kwargs["delete_existing_user_group_quota_settings"] is True

    def test_main_attach_refused_when_attached_to_another_policy(self):
        module = _module(_base_params(file_systems=["fs1"]))
        blade = _blade(policy=_array_policy(), attached="other")
        _run(module, blade)
        module.fail_json.assert_called_once()
        assert "already attached to quota policy other" in (
            module.fail_json.call_args[1]["msg"]
        )
        blade.post_user_group_quota_policies_file_systems.assert_not_called()

    def test_main_attach_error_includes_legacy_quota_hint(self):
        module = _module(_base_params(file_systems=["fs1"]))
        blade = _blade(policy=_array_policy())
        blade.post_user_group_quota_policies_file_systems.return_value = _response(400)
        message = "Filesystem already has quotas configured from purequota"
        with patch(MODULE + ".get_error_message", return_value=message):
            _run(module, blade)
        msg = module.fail_json.call_args[1]["msg"]
        assert "Failed to attach quota policy qp1 to file system fs1" in msg
        assert "delete_existing_quotas=true" in msg

    def test_main_attach_usage_refusal_gets_only_the_usage_hint(self):
        """The usage refusal mentions a quota limit, but only the
        ignore_usage hint applies to it."""
        module = _module(_base_params(file_systems=["fs1"]))
        blade = _blade(policy=_array_policy())
        blade.post_user_group_quota_policies_file_systems.return_value = _response(400)
        message = (
            "Current user/group usage can be higher than their provisioned "
            "quota limit. Please use ignore usage option to proceed."
        )
        with patch(MODULE + ".get_error_message", return_value=message):
            _run(module, blade)
        msg = module.fail_json.call_args[1]["msg"]
        assert "Failed to attach quota policy qp1 to file system fs1" in msg
        assert "Set ignore_usage=true" in msg
        assert "delete_existing_quotas=true" not in msg

    def test_main_attach_sid_refusal_gets_no_hint(self):
        module = _module(_base_params(file_systems=["fs1"]))
        blade = _blade(policy=_array_policy())
        blade.post_user_group_quota_policies_file_systems.return_value = _response(400)
        message = (
            "Filesystem cannot be attached to a user-group-quota policy "
            "with SID based rules"
        )
        with patch(MODULE + ".get_error_message", return_value=message):
            _run(module, blade)
        msg = module.fail_json.call_args[1]["msg"]
        assert msg.endswith(message)

    def test_main_attach_fails_when_attached_policy_get_errors(self):
        module = _module(_base_params(file_systems=["fs1"]))
        blade = _blade(policy=_array_policy())
        blade.get_file_systems_user_group_quota_policies.return_value = _response(400)
        _run(module, blade)
        module.fail_json.assert_called_once()
        assert "Failed to get the quota policy of file system fs1" in (
            module.fail_json.call_args[1]["msg"]
        )
        _assert_no_writes(blade)

    def test_main_fails_when_members_get_errors(self):
        module = _module(_base_params(file_systems=["fs1"]))
        blade = _blade(policy=_array_policy())
        blade.get_user_group_quota_policies_members.return_value = _response(400)
        _run(module, blade)
        module.fail_json.assert_called_once()
        assert "Failed to get members of quota policy qp1" in (
            module.fail_json.call_args[1]["msg"]
        )
        _assert_no_writes(blade)

    def test_main_detaches_unlisted_file_system(self):
        module = _module(_base_params(file_systems=[]))
        blade = _blade(policy=_array_policy(), members=["fs1"])
        _run(module, blade)
        blade.delete_user_group_quota_policies_file_systems.assert_called_once_with(
            policy_names=["qp1"], member_names=["fs1"]
        )
        blade.post_user_group_quota_policies_file_systems.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_main_refused_attachment_leaves_the_others_attached(self):
        """A swap attaches the new file system first: when the array refuses
        it, the policy stays on the file system it had."""
        module = _module(_base_params(file_systems=["fs2"]))
        blade = _blade(policy=_array_policy(), members=["fs1"])
        blade.post_user_group_quota_policies_file_systems.return_value = _response(400)
        _run(module, blade)
        module.fail_json.assert_called_once()
        assert "Failed to attach quota policy qp1 to file system fs2" in (
            module.fail_json.call_args[1]["msg"]
        )
        blade.delete_user_group_quota_policies_file_systems.assert_not_called()

    def test_main_swap_attaches_before_it_detaches(self):
        module = _module(_base_params(file_systems=["fs2"]))
        blade = _blade(policy=_array_policy(), members=["fs1"])
        _run(module, blade)
        calls = [
            (name, kwargs["member_names"])
            for name, _args, kwargs in blade.method_calls
            if name.endswith("_file_systems")
        ]
        assert calls == [
            ("post_user_group_quota_policies_file_systems", ["fs2"]),
            ("delete_user_group_quota_policies_file_systems", ["fs1"]),
        ]
        assert module.exit_json.call_args[1]["changed"] is True

    def test_main_members_check_mode_reports_without_writes(self):
        module = _module(_base_params(file_systems=["fs1"]), check_mode=True)
        blade = _blade(policy=_array_policy())
        _run(module, blade)
        _assert_no_writes(blade)
        assert module.exit_json.call_args[1]["changed"] is True

    def test_main_rename_patches_name_last(self):
        module = _module(_base_params(rename="qp2"))
        blade = _blade()
        _by_name(blade, _array_policy())
        with patch(MODULE + ".UserGroupQuotaPolicy", side_effect=_Body) as policy_model:
            _run(module, blade)
        policy_model.assert_called_once_with(name="qp2")
        assert blade.patch_user_group_quota_policies.call_args[1]["names"] == ["qp1"]
        assert module.exit_json.call_args[1]["changed"] is True
        # the facts are read back under the new name
        assert module.exit_json.call_args[1]["policy"]["name"] == "qp2"

    def test_main_rename_already_applied_is_idempotent(self):
        module = _module(_base_params(rename="qp2"))
        blade = _blade()
        blade.get_user_group_quota_policies.side_effect = [
            _no_policy(),
            _response(200, [_array_policy(name="qp2")]),
            _response(200, [_array_policy(name="qp2")]),
        ]
        _run(module, blade)
        _assert_no_writes(blade)
        assert module.exit_json.call_args[1]["changed"] is False
        assert module.exit_json.call_args[1]["policy"]["name"] == "qp2"

    def test_main_delete_detaches_members_then_deletes(self):
        module = _module(_base_params(state="absent"))
        blade = _blade(policy=_array_policy(), members=["fs1", "fs2"])
        _run(module, blade)
        assert blade.delete_user_group_quota_policies_file_systems.call_count == 2
        detached = sorted(
            call[1]["member_names"][0]
            for call in blade.delete_user_group_quota_policies_file_systems.call_args_list
        )
        assert detached == ["fs1", "fs2"]
        blade.delete_user_group_quota_policies.assert_called_once_with(ids=["qp1-id"])
        assert module.exit_json.call_args[1]["changed"] is True

    def test_main_delete_fails_on_api_error(self):
        module = _module(_base_params(state="absent"))
        blade = _blade(policy=_array_policy())
        blade.delete_user_group_quota_policies.return_value = _response(400)
        _run(module, blade)
        module.fail_json.assert_called_once()
        assert "Failed to delete quota policy" in module.fail_json.call_args[1]["msg"]

    def test_main_delete_nonexistent_is_noop(self):
        module = _module(_base_params(state="absent"))
        blade = _blade()
        _run(module, blade)
        _assert_no_writes(blade)
        assert module.exit_json.call_args[1]["changed"] is False

    def test_main_delete_check_mode_skips_calls(self):
        module = _module(_base_params(state="absent"), check_mode=True)
        blade = _blade(policy=_array_policy(), members=["fs1"])
        _run(module, blade)
        _assert_no_writes(blade)
        assert module.exit_json.call_args[1]["changed"] is True

    def test_main_update_replace_failure_restores_original_rule(self):
        """When the re-add after a delete is rejected, the original rule is
        put back and the module fails with the array message."""
        module = _module(
            _base_params(rules=[_rule_param("user", "10G", id=1001, enforced=False)])
        )
        blade = _blade(
            policy=_array_policy(),
            rules=[_array_rule("qp1.1", "user", 10 * GIB, id=1001, enforced=True)],
        )
        rejected = _response(400)
        blade.post_user_group_quota_policies_rules.side_effect = [
            rejected,
            _response(200),
        ]
        message = "Policy cannot have unenforced rules."
        with patch(MODULE + ".UserGroupQuotaPolicyRulePost") as rule_post, patch(
            MODULE + ".get_error_message", return_value=message
        ):
            _run(module, blade)
        blade.delete_user_group_quota_policies_rules.assert_called_once_with(
            ids=["qp1.1-id"], policy_names=["qp1"]
        )
        assert blade.post_user_group_quota_policies_rules.call_count == 2
        first, second = [call[1] for call in rule_post.call_args_list]
        assert first["enforced"] is False
        assert second["enforced"] is True
        assert second["quota_limit"] == 10 * GIB
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "Failed to replace user id 1001 rule of quota policy qp1" in msg
        assert message in msg

    def test_main_update_patches_before_deleting(self):
        """Rule names renumber after a delete, so in-place patches (by id)
        are issued before any rule is removed."""
        module = _module(_base_params(rules=[_rule_param("user", "15G", id=1001)]))
        blade = _blade(
            policy=_array_policy(),
            rules=[
                _array_rule("qp1.1", "user", 10 * GIB, id=1001),
                _array_rule("qp1.2", "group", 10 * GIB, id=2001),
            ],
        )
        _run(module, blade)
        calls = [name for name, _args, _kwargs in blade.method_calls]
        assert calls.index("patch_user_group_quota_policies_rules") < calls.index(
            "delete_user_group_quota_policies_rules"
        )
        assert blade.patch_user_group_quota_policies_rules.call_args[1]["ids"] == [
            "qp1.1-id"
        ]
        assert blade.delete_user_group_quota_policies_rules.call_args[1]["ids"] == [
            "qp1.2-id"
        ]
        assert module.exit_json.call_args[1]["changed"] is True

    def test_main_update_enable_attached_policy_always_skips_usage_check(self):
        """Enabling an attached policy also sends ignore_usage (array requirement)."""
        module = _module(_base_params(enabled=True))
        blade = _blade(policy=_array_policy(enabled=False), members=["fs1"])
        _run(module, blade)
        kwargs = blade.patch_user_group_quota_policies.call_args[1]
        assert kwargs["names"] == ["qp1"]
        assert kwargs["ignore_usage"] is True
        blade.post_user_group_quota_policies_file_systems.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_main_update_enable_attached_policy_with_ignore_usage(self):
        module = _module(_base_params(enabled=True, ignore_usage=True))
        blade = _blade(policy=_array_policy(enabled=False), members=["fs1"])
        _run(module, blade)
        kwargs = blade.patch_user_group_quota_policies.call_args[1]
        assert kwargs["ignore_usage"] is True


class TestPurefbQuotaPolicyAbsent:
    """state=absent reports ok for what is not there and deletes nothing that
    the task does not name"""

    NO_NAMES = ["qp1,qp2", "qp1,", ",qp1", "qp*", "qp1*", "*", "", "  ", "qp1\nqp2"]

    @staticmethod
    def _two_policies():
        blade = _blade()
        first, second = _array_policy("qp1"), _array_policy("qp2")
        _as_the_array_reads(blade, first, second)
        blade.get_user_group_quota_policies_members.return_value = _response(
            200, [_member("fs1")]
        )
        return blade

    def test_module_runs_with_the_name_helpers_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        helper = "absent_unless_one_object_name"
        assert getattr(sys.modules[MODULE], helper) is getattr(real_common, helper)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", NO_NAMES)
    def test_name_of_no_policy_ends_the_removal_unchanged(self, check_mode, name):
        """Also a list or a pattern that the array answers with one policy."""
        blade = self._two_policies()
        module = _module(_base_params(name=name, state="absent"), check_mode)
        stand_ins = _run(module, blade)
        warning = _unchanged(module, warnings=1)
        assert warning.startswith("name {0!r} is not the name of one".format(name))
        assert warning.endswith("Nothing was removed.")
        stand_ins["get_system"].assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize(
        "name, shown",
        [
            ("realm1::qp*", "name 'qp*'"),
            ("realm1::qp1,", "name 'qp1,'"),
            ("realm1::", "name ''"),
            ("::qp1", "realm of name ''"),
            ("realm*::qp1", "realm of name 'realm*'"),
            ("realm1,realm2::qp1", "realm of name 'realm1,realm2'"),
        ],
    )
    def test_each_part_of_a_name_in_a_realm_is_one_name(self, name, shown):
        blade = self._two_policies()
        module = _module(_base_params(name=name, state="absent"))
        stand_ins = _run(module, blade)
        assert _unchanged(module, warnings=1).startswith(shown + " is not")
        stand_ins["get_system"].assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("name", ["qp1,qp2", "qp1,", "qp*", "*"])
    def test_only_a_removing_task_is_settled_by_its_name(self, name):
        """state=present reads such a name as before."""
        blade = self._two_policies()
        module = _module(_base_params(name=name), check_mode=True)
        stand_ins = _run(module, blade)
        module.warn.assert_not_called()
        stand_ins["get_system"].assert_called_once()
        first_read = blade.get_user_group_quota_policies.call_args_list[0]
        assert first_read[1] == {"names": [name]}

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["qp9", "realm1::qp1", "norealm::qp1"])
    def test_missing_policy_is_unchanged(self, check_mode, name):
        blade = self._two_policies()
        module = _module(_base_params(name=name, state="absent"), check_mode)
        _run(module, blade)
        _unchanged(module)
        blade.get_user_group_quota_policies.assert_called_once_with(names=[name])
        _assert_no_writes(blade)

    @pytest.mark.parametrize("name", ["qp1", "QP1", " qp1 ", "  Qp1"])
    def test_policy_is_deleted_under_what_the_array_has_for_it(self, name):
        blade = self._two_policies()
        module = _module(_base_params(name=name, state="absent"))
        _run(module, blade)
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        blade.delete_user_group_quota_policies_file_systems.assert_called_once_with(
            policy_names=["qp1"], member_names=["fs1"]
        )
        blade.delete_user_group_quota_policies.assert_called_once_with(ids=["qp1-id"])

    @pytest.mark.parametrize("state", ["absent", "present"])
    @pytest.mark.parametrize("check_mode", [True, False])
    def test_refused_read_fails_with_the_array_message(self, state, check_mode):
        """A refused read is no proof that the policy does not exist."""
        blade = _blade()
        blade.get_user_group_quota_policies.return_value = _response(
            403, message=NOT_PERMITTED
        )
        module = _module(_base_params(state=state), check_mode)
        _run(module, blade)
        assert _failure(module) == (
            "Failed to get quota policy qp1. Error: " + NOT_PERMITTED
        )
        _assert_no_writes(blade)

    def test_refused_read_without_a_message_fails(self):
        blade = _blade()
        blade.get_user_group_quota_policies.return_value = _response(500)
        module = _module(_base_params(state="absent"))
        _run(module, blade)
        assert (
            _failure(module) == "Failed to get quota policy qp1. Error: Unknown error"
        )

    def test_refused_read_of_the_new_name_fails(self):
        blade = _blade()
        blade.get_user_group_quota_policies.side_effect = [
            _response(200, [_array_policy()]),
            _response(403, message=NOT_PERMITTED),
        ]
        module = _module(_base_params(rename="qp2"))
        _run(module, blade)
        assert _failure(module) == (
            "Failed to get quota policy qp2. Error: " + NOT_PERMITTED
        )
        _assert_no_writes(blade)

    @pytest.mark.parametrize("state", ["absent", "present"])
    @pytest.mark.parametrize("check_mode", [True, False])
    def test_context_not_in_the_fleet_fails_the_task(self, state, check_mode):
        blade = _blade()
        blade.get_user_group_quota_policies.return_value = _response(
            400, message=NO_ARRAY
        )
        module = _module(_base_params(state=state, context="array9"), check_mode)
        _run(module, blade)
        assert _failure(module) == (
            "Array array9 named in context is not in the fleet. "
            "Error: Cannot find array in fleet"
        )
        blade.get_user_group_quota_policies.assert_called_once_with(
            names=["qp1"], context_names=["array9"]
        )
        _assert_no_writes(blade)

    RULES_THAT_ARE_NOT_VALID = [
        [_rule_param("user", "lots", id=1)],
        [_rule_param("user", "1G")],
        [_rule_param("user", None, id=1)],
        [_rule_param("user", "0", id=1)],
        [_rule_param("user-default", "1G", id=5)],
        [_rule_param("group", "1G", sid="S-1-5-21")],
        [_rule_param("user", "1G", id=1), _rule_param("user", "2G", id=1)],
    ]

    @pytest.mark.parametrize("rules", RULES_THAT_ARE_NOT_VALID)
    @pytest.mark.parametrize("exists", [True, False])
    @pytest.mark.parametrize("check_mode", [True, False])
    def test_rules_are_not_looked_at(self, rules, exists, check_mode):
        """A removal uses no rule, so what the rules hold decides nothing."""
        blade = _blade(policy=_array_policy() if exists else None)
        module = _module(_base_params(state="absent", rules=rules), check_mode)
        _run(module, blade)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=exists)
        if exists and not check_mode:
            blade.delete_user_group_quota_policies.assert_called_once_with(
                ids=["qp1-id"]
            )
        else:
            _assert_no_writes(blade)

    @pytest.mark.parametrize("rules", RULES_THAT_ARE_NOT_VALID)
    def test_rules_are_checked_with_state_present(self, rules):
        blade = _blade()
        module = _module(_base_params(rules=rules))
        _run(module, blade)
        _failure(module)
        _assert_no_writes(blade)

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_rule_without_quota_limit_fails_before_the_array_is_contacted(
        self, check_mode
    ):
        """quota_limit is required where the rules are used."""
        blade = _blade(policy=_array_policy())
        rules = [_rule_param("user", "1G", id=1), _rule_param("group", None, id=2)]
        module = _module(_base_params(rules=rules), check_mode)
        stand_ins = _run(module, blade)
        assert _failure(module) == (
            "missing required arguments: quota_limit found in rules"
        )
        stand_ins["get_system"].assert_not_called()
        assert blade.mock_calls == []

    def test_argument_check_does_not_ask_for_quota_limit(self):
        """It would refuse a state=absent task for a value it does not use."""
        module = _module(_base_params(state="absent"))
        with patch(MODULE + ".purefb_argument_spec", return_value={}):
            stand_ins = _run(module, _blade())
        rules = stand_ins["AnsibleModule"].call_args[0][0]["rules"]
        assert rules["options"]["quota_limit"] == {"type": "str"}
        assert rules["options"]["type"]["required"] is True

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["qp1", "qp*"])
    def test_array_without_quota_policies_has_nothing_to_delete(self, check_mode, name):
        """An array below REST 2.25 has no quota policy."""
        blade = _blade(policy=_array_policy())
        module = _module(_base_params(name=name, state="absent"), check_mode)
        _run(module, blade, api_too_old=True)
        _unchanged(module, warnings=0 if name == "qp1" else 1)
        blade.get_user_group_quota_policies.assert_not_called()
        _assert_no_writes(blade)

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_array_without_quota_policies_cannot_ask_another_array(self, check_mode):
        """With a context the task is for another array of the fleet."""
        blade = _blade()
        module = _module(_base_params(state="absent", context="array2"), check_mode)
        _run(module, blade, api_too_old=True)
        assert "REST version not supported" in _failure(module)
        blade.get_user_group_quota_policies.assert_not_called()

    @pytest.mark.parametrize("state", ["absent", "present"])
    def test_fleet_member_defaults_to_the_local_array(self, state):
        blade = _blade(policy=_array_policy())
        blade.get_fleets.return_value = _response(200, [Mock()])
        blade.get_arrays.return_value = _response(200, [_array_policy("array1")])
        module = _module(_base_params(state=state), check_mode=True)
        _run(module, blade)
        module.fail_json.assert_not_called()
        assert module.params["context"] == "array1"
        blade.get_user_group_quota_policies.assert_called_with(
            names=["qp1"], context_names=["array1"]
        )

    @pytest.mark.parametrize("state", ["absent", "present"])
    @pytest.mark.parametrize(
        "answer, reason",
        [
            (_response(403, message=NOT_PERMITTED), NOT_PERMITTED),
            (_response(200, []), "the array returned no array."),
        ],
    )
    def test_refused_read_of_the_array_name_fails(self, state, answer, reason):
        """No traceback: the task fails with the reason."""
        blade = _blade(policy=_array_policy())
        blade.get_fleets.return_value = _response(200, [Mock()])
        blade.get_arrays.return_value = answer
        module = _module(_base_params(state=state))
        _run(module, blade)
        assert _failure(module) == (
            "Failed to get the name of the array. Error: " + reason
        )
        blade.get_user_group_quota_policies.assert_not_called()
        _assert_no_writes(blade)

    def test_array_name_is_not_read_outside_a_fleet(self):
        blade = _blade(policy=_array_policy())
        module = _module(_base_params(state="absent"), check_mode=True)
        _run(module, blade)
        blade.get_arrays.assert_not_called()
        blade.get_user_group_quota_policies.assert_called_once_with(names=["qp1"])


class TestPurefbQuotaPolicyRealm:
    """Realm policies (realm::name): rename resolution and lookups by policy id"""

    # ---- the name a rename resolves to

    def test_resolve_rename_none_without_rename(self):
        module = _module(_base_params(name="realm1::qp1"))
        assert _resolve_rename(module) is None
        module.fail_json.assert_not_called()

    def test_resolve_rename_bare_name_takes_the_realm_of_the_policy(self):
        module = _module(_base_params(name="realm1::qp1", rename="qp2"))
        assert _resolve_rename(module) == "realm1::qp2"

    def test_resolve_rename_name_in_the_same_realm_is_kept(self):
        module = _module(_base_params(name="realm1::qp1", rename="realm1::qp2"))
        assert _resolve_rename(module) == "realm1::qp2"

    def test_resolve_rename_bare_name_of_array_level_policy_is_kept(self):
        module = _module(_base_params(name="qp1", rename="qp2"))
        assert _resolve_rename(module) == "qp2"
        module.fail_json.assert_not_called()

    def test_resolve_rename_into_another_realm_fails(self):
        module = _module(_base_params(name="realm1::qp1", rename="other::qp2"))
        with pytest.raises(SystemExit):
            _resolve_rename(module)
        msg = module.fail_json.call_args[1]["msg"]
        assert "Cannot rename quota policy realm1::qp1 to other::qp2" in msg
        assert "cannot change the realm" in msg
        assert msg.endswith("Give the new name without a realm or as realm1::<name>.")

    def test_resolve_rename_of_array_level_policy_into_a_realm_fails(self):
        module = _module(_base_params(name="qp1", rename="realm1::qp2"))
        with pytest.raises(SystemExit):
            _resolve_rename(module)
        msg = module.fail_json.call_args[1]["msg"]
        assert "Cannot rename quota policy qp1 to realm1::qp2" in msg
        assert msg.endswith("Give the new name without a realm.")

    # ---- rename of a realm policy

    def test_main_bare_rename_three_runs_stay_in_the_realm(self):
        """The array keeps a realm policy in its realm when the new name is
        bare. Runs 2 and 3 of the task must find it there, create no stray
        policy and leave the array-level policy of that bare name alone."""
        realm_policy = _array_policy("realm1::qp1")
        namesake = _array_policy("qp2")
        blade = _blade()
        known = _by_name(blade, realm_policy, namesake)
        _rules_by_policy(
            blade,
            [
                _policy_rule(realm_policy, 1001, GIB),
                _policy_rule(namesake, 3003, 2 * GIB),
            ],
        )
        results = []
        with patch(MODULE + ".UserGroupQuotaPolicy", side_effect=_Body) as model:
            for _run_number in range(3):
                module = _module(
                    _base_params(
                        name="realm1::qp1",
                        rename="qp2",
                        enabled=False,
                        rules=[_rule_param("user", "1G", id=1001)],
                    )
                )
                _run(module, blade)
                module.fail_json.assert_not_called()
                results.append(module.exit_json.call_args[1])
        assert [result["changed"] for result in results] == [True, False, False]
        assert [result["policy"]["name"] for result in results] == ["realm1::qp2"] * 3
        assert [result["policy"]["enabled"] for result in results] == [False] * 3
        for result in results:
            assert [rule["subject"]["id"] for rule in result["policy"]["rules"]] == [
                1001
            ]
        # run 1 disabled the policy and sent the full new name; nothing after
        assert [call[1] for call in model.call_args_list] == [
            {"enabled": False},
            {"name": "realm1::qp2"},
        ]
        assert sorted(known) == ["qp2", "realm1::qp2"]
        assert namesake.enabled is True
        blade.post_user_group_quota_policies.assert_not_called()
        blade.post_user_group_quota_policies_rules.assert_not_called()
        blade.delete_user_group_quota_policies_rules.assert_not_called()
        for call in blade.get_user_group_quota_policies.call_args_list:
            assert call[1]["names"] != ["qp2"]

    def test_main_bare_rename_check_mode_is_honest(self):
        """Check mode reports the pending rename, writes nothing, and reports
        no change once the policy carries the new name in its realm."""
        blade = _blade()
        known = _by_name(blade, _array_policy("realm1::qp1"), _array_policy("qp2"))
        params = dict(name="realm1::qp1", rename="qp2")

        before = _module(_base_params(**params), check_mode=True)
        _run(before, blade)
        _assert_no_writes(blade)
        assert before.exit_json.call_args[1]["changed"] is True
        # check mode reports the state before the change
        assert before.exit_json.call_args[1]["policy"]["name"] == "realm1::qp1"

        with patch(MODULE + ".UserGroupQuotaPolicy", side_effect=_Body):
            _run(_module(_base_params(**params)), blade)
        assert sorted(known) == ["qp2", "realm1::qp2"]

        after = _module(_base_params(**params), check_mode=True)
        _run(after, blade)
        assert after.exit_json.call_args[1]["changed"] is False
        assert after.exit_json.call_args[1]["policy"]["name"] == "realm1::qp2"

    def test_main_rename_with_the_full_name_of_the_realm(self):
        blade = _blade()
        known = _by_name(blade, _array_policy("realm1::qp1"))
        results = []
        with patch(MODULE + ".UserGroupQuotaPolicy", side_effect=_Body) as model:
            for _run_number in range(2):
                module = _module(_base_params(name="realm1::qp1", rename="realm1::qp2"))
                _run(module, blade)
                results.append(module.exit_json.call_args[1])
        model.assert_called_once_with(name="realm1::qp2")
        assert [result["changed"] for result in results] == [True, False]
        assert [result["policy"]["name"] for result in results] == ["realm1::qp2"] * 2
        assert sorted(known) == ["realm1::qp2"]

    def test_main_rename_to_own_leaf_name_is_a_noop(self):
        module = _module(_base_params(name="realm1::qp1", rename="qp1"))
        blade = _blade()
        _by_name(blade, _array_policy("realm1::qp1"))
        _run(module, blade)
        _assert_no_writes(blade)
        assert module.exit_json.call_args[1]["changed"] is False
        assert module.exit_json.call_args[1]["policy"]["name"] == "realm1::qp1"

    def test_main_missing_realm_policy_with_rename_is_created_as_name(self):
        """Neither name exists: the policy is created as name, and the bare
        new name is never looked up at the array level."""
        module = _module(_base_params(name="realm1::qp1", rename="qp2"))
        blade = _blade()
        known = _by_name(blade, _array_policy("qp2"))
        _run(module, blade)
        assert sorted(known) == ["qp2", "realm1::qp1"]
        assert module.exit_json.call_args[1]["changed"] is True
        assert module.exit_json.call_args[1]["policy"]["name"] == "realm1::qp1"
        blade.patch_user_group_quota_policies.assert_not_called()
        for call in blade.get_user_group_quota_policies.call_args_list:
            assert call[1]["names"] != ["qp2"]

    # ---- renames that are refused before anything is written

    def test_main_rename_into_another_realm_fails_before_any_call(self):
        module = _module(
            _base_params(name="realm1::qp1", rename="other::qp2", enabled=False)
        )
        blade = _blade()
        _by_name(blade, _array_policy("realm1::qp1", enabled=True))
        _run(module, blade)
        module.fail_json.assert_called_once()
        assert "cannot change the realm" in module.fail_json.call_args[1]["msg"]
        blade.get_user_group_quota_policies.assert_not_called()
        _assert_no_writes(blade)

    def test_main_qualified_rename_of_array_level_policy_fails_before_any_call(self):
        module = _module(
            _base_params(rename="realm1::qp2", enabled=False), check_mode=True
        )
        blade = _blade()
        _by_name(blade, _array_policy(enabled=True))
        _run(module, blade)
        module.fail_json.assert_called_once()
        assert "Cannot rename quota policy qp1 to realm1::qp2" in (
            module.fail_json.call_args[1]["msg"]
        )
        blade.get_user_group_quota_policies.assert_not_called()
        _assert_no_writes(blade)

    def test_main_rename_onto_existing_policy_fails_before_any_write(self):
        """enabled, rules and file_systems are applied before the rename, so
        a name that is taken has to be refused first."""
        module = _module(
            _base_params(
                rename="qp2",
                enabled=False,
                rules=[_rule_param("user", "1G", id=1001)],
                file_systems=["fs1"],
            )
        )
        blade = _blade()
        _by_name(blade, _array_policy("qp1", enabled=True), _array_policy("qp2"))
        _run(module, blade)
        module.fail_json.assert_called_once()
        assert module.fail_json.call_args[1]["msg"] == (
            "Cannot rename quota policy qp1 to qp2: "
            "a quota policy named qp2 already exists."
        )
        _assert_no_writes(blade)

    def test_main_bare_rename_onto_existing_realm_policy_is_never_sent(self):
        """The array answers a bare rename onto a realm policy with an
        unexpected error and then lists that policy's attachment without the
        realm, so the request must not reach it, in check mode or not."""
        for check_mode in (True, False):
            module = _module(
                _base_params(name="realm1::qp1", rename="qp2", enabled=False),
                check_mode=check_mode,
            )
            blade = _blade()
            _by_name(blade, _array_policy("realm1::qp1"), _array_policy("realm1::qp2"))
            _run(module, blade)
            module.fail_json.assert_called_once()
            assert module.fail_json.call_args[1]["msg"] == (
                "Cannot rename quota policy realm1::qp1 to realm1::qp2: "
                "a quota policy named realm1::qp2 already exists."
            )
            _assert_no_writes(blade)

    # ---- names that differ only in case

    def test_resolve_rename_keeps_one_spelling_of_the_realm(self):
        """The realm of the policy may be written in another case in rename;
        the resolved name carries the realm as name spells it."""
        for name, rename, sent in (
            ("REALM1::qp1", "realm1::qp2", "REALM1::qp2"),
            ("realm1::qp1", "REALM1::qp2", "realm1::qp2"),
            ("realm1::qp1", "realm1::qp2", "realm1::qp2"),
        ):
            module = _module(_base_params(name=name, rename=rename))
            assert _resolve_rename(module) == sent
            module.fail_json.assert_not_called()

    def test_main_rename_with_the_realm_in_another_case_is_accepted(self):
        """The array compares the realm of the new name with the realm in the
        name the request addresses the policy by, as the two are written,
        and answers another spelling with "Realm can't be changed with
        rename." Both go out with the realm as the array keeps it."""
        for name, rename in (
            ("realm1::qp1", "REALM1::qp2"),
            ("REALM1::qp1", "realm1::qp2"),
            ("REALM1::QP1", "qp2"),
            ("Realm1::qp1", "rEALM1::qp2"),
        ):
            blade = _blade()
            known = _by_name(blade, _array_policy("realm1::qp1"), fold=True)
            results = []
            with patch(MODULE + ".UserGroupQuotaPolicy", side_effect=_Body) as model:
                for _run_number in range(2):
                    module = _module(_base_params(name=name, rename=rename))
                    _run(module, blade)
                    module.fail_json.assert_not_called()
                    results.append(module.exit_json.call_args[1])
            model.assert_called_once_with(name="realm1::qp2")
            assert blade.patch_user_group_quota_policies.call_args[1]["names"] == [
                "realm1::qp1"
            ]
            assert [result["changed"] for result in results] == [True, False]
            assert [result["policy"]["name"] for result in results] == [
                "realm1::qp2"
            ] * 2
            assert sorted(known) == ["realm1::qp2"]

    def test_main_rename_that_only_changes_the_case_fails_before_any_write(self):
        """The array matches names without regard to case, so the new name
        finds the policy itself, and it answers such a rename with "Policy
        already exists." That would come after enabled, rules and
        file_systems were applied, and check mode would report a change."""
        for name, rename, new_name in (
            ("qp1", "QP1", "QP1"),
            ("realm1::qp1", "QP1", "realm1::QP1"),
            ("realm1::qp1", "REALM1::Qp1", "realm1::Qp1"),
            ("REALM1::QP1", "Qp1", "REALM1::Qp1"),
        ):
            realm = "realm1::" if "::" in name else ""
            for check_mode in (True, False):
                module = _module(
                    _base_params(
                        name=name,
                        rename=rename,
                        enabled=False,
                        rules=[_rule_param("user", "1G", id=1001)],
                        file_systems=[realm + "fs1"],
                    ),
                    check_mode=check_mode,
                )
                blade = _blade()
                _by_name(blade, _array_policy(realm + "qp1", enabled=True), fold=True)
                _run(module, blade)
                module.fail_json.assert_called_once()
                assert module.fail_json.call_args[1]["msg"] == (
                    "Cannot rename quota policy {0} to {1}: the new name differs "
                    "from the name of the policy only in case. The array matches "
                    "names without regard to case and does not rename a policy "
                    "to its own name."
                ).format(name, new_name)
                _assert_no_writes(blade)

    def test_main_rename_to_the_name_as_the_array_keeps_it_is_a_noop(self):
        """name is written in another case than the array keeps and rename
        in the case it keeps: the policy already carries the new name."""
        for name, rename, kept in (
            ("QP1", "qp1", "qp1"),
            ("realm1::QP1", "qp1", "realm1::qp1"),
        ):
            module = _module(_base_params(name=name, rename=rename))
            blade = _blade()
            _by_name(blade, _array_policy(kept), fold=True)
            _run(module, blade)
            module.fail_json.assert_not_called()
            _assert_no_writes(blade)
            assert module.exit_json.call_args[1]["changed"] is False
            assert module.exit_json.call_args[1]["policy"]["name"] == kept

    def test_main_rename_to_own_name_in_another_realm_case_is_a_noop(self):
        """The realm is spelled in another case than the array keeps it."""
        module = _module(_base_params(name="REALM1::qp1", rename="realm1::qp1"))
        blade = _blade()
        _by_name(blade, _array_policy("realm1::qp1"), fold=True)
        _run(module, blade)
        module.fail_json.assert_not_called()
        _assert_no_writes(blade)
        assert module.exit_json.call_args[1]["changed"] is False
        assert module.exit_json.call_args[1]["policy"]["name"] == "realm1::qp1"

    def test_main_rename_onto_another_policy_in_another_case_fails(self):
        """A different policy that answers to the new name is still a name
        that is taken, whatever its case."""
        for check_mode in (True, False):
            module = _module(
                _base_params(name="qp1", rename="QP2", enabled=False),
                check_mode=check_mode,
            )
            blade = _blade()
            _by_name(blade, _array_policy("qp1"), _array_policy("qp2"), fold=True)
            _run(module, blade)
            module.fail_json.assert_called_once()
            assert module.fail_json.call_args[1]["msg"] == (
                "Cannot rename quota policy qp1 to QP2: "
                "a quota policy named QP2 already exists."
            )
            _assert_no_writes(blade)

    # ---- file systems: names in another case, and the scope of the policy

    def test_main_file_system_in_another_case_is_not_attached_again(self):
        """The array matches names without regard to case. Detaching the
        file system and attaching it again would be a change on every run."""
        for check_mode in (True, False):
            module = _module(
                _base_params(
                    name="realm1::qp1", file_systems=["REALM1::FS1", "realm1::fs2"]
                ),
                check_mode=check_mode,
            )
            blade = _blade(
                policy=_array_policy("realm1::qp1"),
                members=["realm1::fs1", "realm1::Fs2"],
            )
            _run(module, blade)
            module.fail_json.assert_not_called()
            _assert_no_writes(blade)
            blade.get_file_systems_user_group_quota_policies.assert_not_called()
            assert module.exit_json.call_args[1]["changed"] is False
            assert module.exit_json.call_args[1]["policy"]["file_systems"] == [
                "realm1::Fs2",
                "realm1::fs1",
            ]

    def test_main_file_system_listed_in_two_cases_is_attached_once(self):
        module = _module(_base_params(file_systems=["fs1", "FS1", "fs2"]))
        blade = _blade(policy=_array_policy(), members=["fs2"])
        _run(module, blade)
        blade.post_user_group_quota_policies_file_systems.assert_called_once_with(
            policy_names=["qp1"], member_names=["FS1"]
        )
        blade.delete_user_group_quota_policies_file_systems.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_main_own_policy_in_another_case_is_not_another_policy(self):
        """The file system names the policy it is attached to as the array
        keeps it, which may not be the case the task writes it in."""
        module = _module(_base_params(name="REALM1::QP1", file_systems=["realm1::fs1"]))
        blade = _blade(policy=_array_policy("realm1::qp1"), attached="realm1::qp1")
        _run(module, blade)
        module.fail_json.assert_not_called()
        blade.post_user_group_quota_policies_file_systems.assert_called_once_with(
            policy_names=["realm1::qp1"], member_names=["realm1::fs1"]
        )

    def test_main_file_system_is_sent_with_the_realm_as_the_array_keeps_it(self):
        """The array refuses a file system whose realm is not written as it
        keeps it ("must belong to the same realm"), so the policy and the
        file systems go out with the realm of the name the array keeps."""
        module = _module(
            _base_params(
                name="REALM1::qp1", file_systems=["realm1::FS2", "Realm1::fs3"]
            )
        )
        blade = _blade(policy=_array_policy("realm1::qp1"), members=["realm1::fs1"])
        _run(module, blade)
        module.fail_json.assert_not_called()
        blade.delete_user_group_quota_policies_file_systems.assert_called_once_with(
            policy_names=["realm1::qp1"], member_names=["realm1::fs1"]
        )
        assert [
            call[1]
            for call in blade.post_user_group_quota_policies_file_systems.call_args_list
        ] == [
            {"policy_names": ["realm1::qp1"], "member_names": ["realm1::FS2"]},
            {"policy_names": ["realm1::qp1"], "member_names": ["realm1::fs3"]},
        ]
        assert module.exit_json.call_args[1]["changed"] is True

    def test_main_new_policy_goes_by_the_name_the_array_gave_it(self):
        """A policy created with the realm in another case is kept with the
        realm in its own spelling; its rules and attachments use that name."""
        module = _module(
            _base_params(
                name="REALM1::qp1",
                rules=[_rule_param("user", "1G", id=1001)],
                file_systems=["REALM1::fs1"],
            )
        )
        blade = _blade()
        blade.post_user_group_quota_policies.return_value = _response(
            200, [_array_policy("realm1::qp1")]
        )
        _run(module, blade)
        module.fail_json.assert_not_called()
        assert blade.post_user_group_quota_policies.call_args[1]["names"] == [
            "REALM1::qp1"
        ]
        assert blade.post_user_group_quota_policies_rules.call_args[1][
            "policy_names"
        ] == ["realm1::qp1"]
        blade.post_user_group_quota_policies_file_systems.assert_called_once_with(
            policy_names=["realm1::qp1"], member_names=["realm1::fs1"]
        )
        assert module.exit_json.call_args[1]["changed"] is True

    def test_main_writes_address_the_policy_by_the_name_the_array_keeps(self):
        module = _module(
            _base_params(
                name="REALM1::QP1",
                enabled=False,
                rules=[
                    _rule_param("user", "1G", id=1001),
                    _rule_param("user", "1G", id=1002),
                ],
            )
        )
        policy = _array_policy("realm1::qp1", enabled=True)
        blade = _blade(policy=policy, rules=[_array_rule("realm1::qp1.1", "user", GIB)])
        _run(module, blade)
        module.fail_json.assert_not_called()
        assert blade.patch_user_group_quota_policies.call_args[1]["names"] == [
            "realm1::qp1"
        ]
        for call in blade.post_user_group_quota_policies_rules.call_args_list:
            assert call[1]["policy_names"] == ["realm1::qp1"]
        assert blade.delete_user_group_quota_policies_rules.call_args[1][
            "policy_names"
        ] == ["realm1::qp1"]

    def test_main_delete_detaches_with_the_realm_as_the_array_keeps_it(self):
        module = _module(_base_params(name="REALM1::QP1", state="absent"))
        blade = _blade(policy=_array_policy("realm1::qp1"), members=["realm1::fs1"])
        _run(module, blade)
        module.fail_json.assert_not_called()
        blade.delete_user_group_quota_policies_file_systems.assert_called_once_with(
            policy_names=["realm1::qp1"], member_names=["realm1::fs1"]
        )
        blade.delete_user_group_quota_policies.assert_called_once_with(
            ids=["realm1::qp1-id"]
        )

    def test_main_file_system_outside_the_scope_fails_before_any_call(self):
        """The array refuses such an attachment, but only after enabled and
        rules were applied or a new policy was created, and check mode
        would report a change."""
        in_realm = (
            "a policy in realm realm1 can only be attached to file systems of "
            "that realm, named realm1::<filesystem>"
        )
        array_level = (
            "an array-level policy can only be attached to file systems "
            "outside of any realm"
        )
        for name, file_systems, refused, reason in (
            ("realm1::qp1", ["realm1::fs1", "fs2"], "fs2", in_realm),
            ("realm1::qp1", ["other::fs2"], "other::fs2", in_realm),
            ("qp1", ["fs1", "realm1::fs2"], "realm1::fs2", array_level),
        ):
            for check_mode in (True, False):
                for exists in (True, False):
                    module = _module(
                        _base_params(
                            name=name, file_systems=file_systems, enabled=False
                        ),
                        check_mode=check_mode,
                    )
                    blade = _blade(
                        policy=_array_policy(name) if exists else None,
                        members=[file_systems[0]] if exists else None,
                    )
                    _run(module, blade)
                    module.fail_json.assert_called_once()
                    assert module.fail_json.call_args[1]["msg"] == (
                        "Cannot attach quota policy {0} to file system {1}: {2}."
                    ).format(name, refused, reason)
                    blade.get_user_group_quota_policies.assert_not_called()
                    _assert_no_writes(blade)

    def test_main_file_system_of_the_realm_in_another_case_is_in_scope(self):
        module = _module(_base_params(name="realm1::qp1", file_systems=["REALM1::fs1"]))
        blade = _blade(policy=_array_policy("realm1::qp1"))
        _run(module, blade)
        module.fail_json.assert_not_called()
        blade.post_user_group_quota_policies_file_systems.assert_called_once_with(
            policy_names=["realm1::qp1"], member_names=["realm1::fs1"]
        )

    def test_main_delete_does_not_check_the_scope_of_file_systems(self):
        module = _module(
            _base_params(name="realm1::qp1", state="absent", file_systems=["fs1"])
        )
        blade = _blade(policy=_array_policy("realm1::qp1"))
        _run(module, blade)
        module.fail_json.assert_not_called()
        blade.delete_user_group_quota_policies.assert_called_once_with(
            ids=["realm1::qp1-id"]
        )

    # ---- rules the array lists without the realm of their policy

    def test_main_refused_write_of_rule_listed_without_realm_gets_a_hint(self):
        """After a rename that gave the new name without the realm the array
        lists the rules of a realm policy without it, and refuses to change
        or delete them until the policy is renamed with its full name."""
        for rules, refused, failure in (
            (
                [_rule_param("user", "2G", id=1001)],
                "patch_user_group_quota_policies_rules",
                "Failed to update rule qp2.1 of quota policy realm1::qp2.",
            ),
            (
                [],
                "delete_user_group_quota_policies_rules",
                "Failed to delete rule qp2.1 from quota policy realm1::qp2.",
            ),
        ):
            realm_policy = _array_policy("realm1::qp2")
            blade = _blade()
            _by_name(blade, realm_policy)
            _rules_by_policy(
                blade, [_policy_rule(realm_policy, 1001, GIB, listed_as="qp2")]
            )
            getattr(blade, refused).return_value = _response(400)
            module = _module(_base_params(name="realm1::qp2", rules=rules))
            with patch(
                MODULE + ".get_error_message",
                return_value="Before rule does not exist.",
            ):
                _run(module, blade)
            module.fail_json.assert_called_once()
            msg = module.fail_json.call_args[1]["msg"]
            assert msg.startswith(
                failure + " Error: Before rule does not exist. The array lists "
                "this rule without the realm of its policy"
            )
            assert msg.endswith("in a task of its own, restores the rule names.")

    def test_main_refused_write_of_rule_listed_with_its_policy_gets_no_hint(self):
        for name in ("realm1::qp2", "qp2"):
            policy = _array_policy(name)
            blade = _blade()
            _by_name(blade, policy)
            _rules_by_policy(blade, [_policy_rule(policy, 1001, GIB)])
            blade.patch_user_group_quota_policies_rules.return_value = _response(400)
            module = _module(
                _base_params(name=name, rules=[_rule_param("user", "2G", id=1001)])
            )
            with patch(MODULE + ".get_error_message", return_value="Refused."):
                _run(module, blade)
            module.fail_json.assert_called_once()
            assert module.fail_json.call_args[1]["msg"] == (
                "Failed to update rule {0}.1 of quota policy {0}. Error: Refused."
            ).format(name)

    # ---- rules and attachments are read by policy id

    def test_main_rules_of_array_level_policy_exclude_realm_namesake(self):
        """The array can list the rule of a realm policy under the bare
        policy name, which is the name of an array-level policy; that rule
        must not be reported for, or removed from, the array-level policy."""
        realm_policy = _array_policy("realm1::qp2")
        namesake = _array_policy("qp2")
        blade = _blade()
        _by_name(blade, realm_policy, namesake)
        _rules_by_policy(
            blade,
            [
                _policy_rule(realm_policy, 1001, GIB, listed_as="qp2"),
                _policy_rule(namesake, 3003, 2 * GIB),
            ],
        )
        module = _module(
            _base_params(name="qp2", rules=[_rule_param("user", "2G", id=3003)])
        )
        _run(module, blade)
        _assert_no_writes(blade)
        assert module.exit_json.call_args[1]["changed"] is False
        facts = module.exit_json.call_args[1]["policy"]
        assert [rule["subject"]["id"] for rule in facts["rules"]] == [3003]

    def test_main_rules_of_realm_policy_listed_without_realm_are_found(self):
        realm_policy = _array_policy("realm1::qp2")
        namesake = _array_policy("qp2")
        blade = _blade()
        _by_name(blade, realm_policy, namesake)
        _rules_by_policy(
            blade,
            [
                _policy_rule(realm_policy, 1001, GIB, listed_as="qp2"),
                _policy_rule(namesake, 3003, 2 * GIB),
            ],
        )
        module = _module(
            _base_params(name="realm1::qp2", rules=[_rule_param("user", "1G", id=1001)])
        )
        _run(module, blade)
        _assert_no_writes(blade)
        assert module.exit_json.call_args[1]["changed"] is False
        facts = module.exit_json.call_args[1]["policy"]
        assert [rule["subject"]["id"] for rule in facts["rules"]] == [1001]

    def test_main_members_of_array_level_policy_exclude_realm_namesake(self):
        """The array can list the attachment of a realm policy without the
        realm in either name; by name it then also answers for an array-level
        policy of that name, which is not attached to anything."""
        realm_policy = _array_policy("realm1::qp2")
        namesake = _array_policy("qp2")
        blade = _blade()
        _by_name(blade, realm_policy, namesake)
        _attachments(
            blade, [_attachment(realm_policy, "fs1-id", "fs1", listed_as="qp2")]
        )
        module = _module(_base_params(name="qp2", file_systems=[]))
        _run(module, blade)
        _assert_no_writes(blade)
        assert module.exit_json.call_args[1]["changed"] is False
        assert module.exit_json.call_args[1]["policy"]["file_systems"] == []

    def test_main_members_of_realm_policy_listed_without_realm_are_qualified(self):
        realm_policy = _array_policy("realm1::qp2")
        blade = _blade()
        _by_name(blade, realm_policy)
        _attachments(
            blade, [_attachment(realm_policy, "fs1-id", "fs1", listed_as="qp2")]
        )
        module = _module(_base_params(name="realm1::qp2", file_systems=["realm1::fs1"]))
        _run(module, blade)
        _assert_no_writes(blade)
        assert module.exit_json.call_args[1]["changed"] is False
        assert module.exit_json.call_args[1]["policy"]["file_systems"] == [
            "realm1::fs1"
        ]

    def test_main_delete_realm_policy_with_attachment_listed_without_realm(self):
        """The attachment is found by policy id and detached under the full
        names. rename is not used with state=absent, so its realm is not
        checked."""
        realm_policy = _array_policy("realm1::qp2")
        blade = _blade()
        _by_name(blade, realm_policy)
        _attachments(
            blade, [_attachment(realm_policy, "fs1-id", "fs1", listed_as="qp2")]
        )
        module = _module(
            _base_params(name="realm1::qp2", state="absent", rename="other::qp3")
        )
        _run(module, blade)
        module.fail_json.assert_not_called()
        blade.delete_user_group_quota_policies_file_systems.assert_called_once_with(
            policy_names=["realm1::qp2"], member_names=["realm1::fs1"]
        )
        blade.delete_user_group_quota_policies.assert_called_once_with(
            ids=["realm1::qp2-id"]
        )
        assert module.exit_json.call_args[1]["changed"] is True

    def test_main_delete_array_level_policy_keeps_realm_namesake_attached(self):
        realm_policy = _array_policy("realm1::qp2")
        namesake = _array_policy("qp2")
        blade = _blade()
        _by_name(blade, realm_policy, namesake)
        _attachments(
            blade, [_attachment(realm_policy, "fs1-id", "fs1", listed_as="qp2")]
        )
        module = _module(_base_params(name="qp2", state="absent"))
        _run(module, blade)
        module.fail_json.assert_not_called()
        blade.delete_user_group_quota_policies_file_systems.assert_not_called()
        blade.delete_user_group_quota_policies.assert_called_once_with(ids=["qp2-id"])
        assert module.exit_json.call_args[1]["changed"] is True

    def test_main_create_realm_policy_attaches_and_reads_members_by_id(self):
        module = _module(_base_params(name="realm1::qp1", file_systems=["realm1::fs1"]))
        blade = _blade()
        known = _by_name(blade)
        records = []
        _attachments(blade, records)

        def attach(**kwargs):
            policy = known[kwargs["policy_names"][0]]
            name = kwargs["member_names"][0]
            records.append(_attachment(policy, name + "-id", name))
            return _response(200)

        blade.post_user_group_quota_policies_file_systems.side_effect = attach
        _run(module, blade)
        assert sorted(known) == ["realm1::qp1"]
        blade.post_user_group_quota_policies_file_systems.assert_called_once_with(
            policy_names=["realm1::qp1"], member_names=["realm1::fs1"]
        )
        blade.delete_user_group_quota_policies_file_systems.assert_not_called()
        assert [
            call[1]
            for call in blade.get_user_group_quota_policies_members.call_args_list
        ] == [{"policy_ids": ["realm1::qp1-id"]}]
        assert module.exit_json.call_args[1]["changed"] is True
        assert module.exit_json.call_args[1]["policy"]["file_systems"] == [
            "realm1::fs1"
        ]

    # ---- array-level policies next to a realm namesake

    def test_main_array_level_rename_ignores_realm_namesake(self):
        """An array-level policy is renamed to a name that a realm policy
        carries inside its realm: the two names are different policies."""
        realm_policy = _array_policy("realm1::qp2", enabled=False)
        blade = _blade()
        known = _by_name(blade, _array_policy("qp1"), realm_policy)
        results = []
        with patch(MODULE + ".UserGroupQuotaPolicy", side_effect=_Body) as model:
            for _run_number in range(2):
                module = _module(_base_params(name="qp1", rename="qp2", enabled=True))
                _run(module, blade)
                module.fail_json.assert_not_called()
                results.append(module.exit_json.call_args[1])
        model.assert_called_once_with(name="qp2")
        assert [result["changed"] for result in results] == [True, False]
        assert [result["policy"]["name"] for result in results] == ["qp2", "qp2"]
        assert sorted(known) == ["qp2", "realm1::qp2"]
        assert realm_policy.enabled is False
        for call in blade.get_user_group_quota_policies.call_args_list:
            assert call[1]["names"] != ["realm1::qp2"]


NO_FILE_SYSTEM = "File system does not exist."
HAS_A_POLICY = "File system already has a quota policy."
BAD_NAME = "Invalid policy name."
SDK_MODELS = (
    "UserGroupQuotaPolicy",
    "UserGroupQuotaPolicyPost",
    "UserGroupQuotaPolicyRulePatch",
    "UserGroupQuotaPolicyRulePost",
    "UserGroupQuotaSubject",
)


class _QuotaArray:
    """A stand-in array with the quota policies p1 and p2, which changes with
    what it is sent.

    p1 has a rule for user 1001 and is attached to fsA, p2 has a rule for user
    2002 and is attached to fsB; fsC has no quota policy. A policy is read by
    name as Purity//FB 4.8.8 reads one: a comma separates names, an empty
    entry is dropped, the policies of a list are answered in another order
    than the list has, a list with a name that does not exist is refused,
    and * is no pattern. Letter case and white space around a name do not
    matter. The attachments of a file system are read with * as a pattern,
    as file systems are. A write takes one name.
    """

    def __init__(self):
        self.policies = [_array_policy("p1"), _array_policy("p2")]
        self.rules = dict(
            (policy.id, [_policy_rule(policy, uid, limit * GIB)])
            for policy, uid, limit in zip(self.policies, (1001, 2002), (10, 20))
        )
        self.members = {"p1-id": ["fsA"], "p2-id": ["fsB"]}
        self.file_systems = ["fsA", "fsB", "fsC"]
        blade = Mock()
        blade.get_fleets.return_value = _response(200, [])
        for name in (
            "get_user_group_quota_policies",
            "get_user_group_quota_policies_rules",
            "get_user_group_quota_policies_members",
            "get_file_systems_user_group_quota_policies",
        ) + WRITE_METHODS:
            getattr(blade, name).side_effect = getattr(self, "_" + name)
        self.blade = blade

    def holds(self):
        """What the array holds: per policy enabled, rule users, file systems."""
        return dict(
            (
                policy.name,
                (
                    policy.enabled,
                    sorted(rule.subject.id for rule in self.rules[policy.id]),
                    sorted(self.members[policy.id]),
                ),
            )
            for policy in self.policies
        )

    def written(self):
        return [
            request[0]
            for request in self.blade.mock_calls
            if request[0] in WRITE_METHODS
        ]

    def _policy(self, name):
        """The policy a write addresses by one name, or None."""
        for policy in self.policies:
            if policy.name.lower() == name.strip().lower():
                return policy
        return None

    def _file_system(self, name):
        for file_system in self.file_systems:
            if file_system.lower() == name.strip().lower():
                return file_system
        return None

    def _get_user_group_quota_policies(self, names, **kwargs):
        parts = [part.strip() for part in names[0].split(",") if part.strip()]
        if not parts:
            return _response(400, message=NO_NAME)
        found = [self._policy(part) for part in parts]
        if None in found:
            return _no_policy()
        return _response(200, list(reversed(found)))

    def _get_user_group_quota_policies_rules(self, filter, **kwargs):
        return _response(200, list(self.rules[filter.split("'")[1]]))

    def _get_user_group_quota_policies_members(self, policy_ids, **kwargs):
        return _response(200, [_member(name) for name in self.members[policy_ids[0]]])

    def _get_file_systems_user_group_quota_policies(self, member_names, **kwargs):
        found = []
        for part in [part.strip() for part in member_names[0].split(",")]:
            hits = [
                name
                for name in self.file_systems
                if part and fnmatchcase(name.lower(), part.lower())
            ]
            if not hits:
                return _response(400, message=NO_FILE_SYSTEM)
            found.extend(hits)
        return _response(
            200,
            [
                _attached(policy.name)
                for name in found
                for policy in self.policies
                if name in self.members[policy.id]
            ],
        )

    def _post_user_group_quota_policies(self, names, policy, **kwargs):
        name = names[0]
        if "," in name or "*" in name or not name.strip() or self._policy(name):
            return _response(400, message=BAD_NAME)
        created = _array_policy(name, getattr(policy, "enabled", True))
        self.policies.append(created)
        self.rules[created.id] = []
        self.members[created.id] = []
        return _response(200, [created])

    def _patch_user_group_quota_policies(self, names, policy, **kwargs):
        found = self._policy(names[0])
        if found is None:
            return _no_policy()
        if isinstance(getattr(policy, "enabled", None), bool):
            found.enabled = policy.enabled
        if isinstance(getattr(policy, "name", None), str):
            found.name = policy.name
        return _response(200, [found])

    def _delete_user_group_quota_policies(self, ids, **kwargs):
        self.policies = [policy for policy in self.policies if policy.id != ids[0]]
        return _response(200)

    def _post_user_group_quota_policies_rules(self, policy_names, rule, **kwargs):
        found = self._policy(policy_names[0])
        if found is None:
            return _no_policy()
        self.rules[found.id].append(
            _policy_rule(found, rule.subject.id, rule.quota_limit)
        )
        return _response(200)

    def _patch_user_group_quota_policies_rules(self, ids, rule, **kwargs):
        for rules in self.rules.values():
            for known in rules:
                if known.id == ids[0]:
                    known.quota_limit = rule.quota_limit
        return _response(200)

    def _delete_user_group_quota_policies_rules(self, ids, policy_names, **kwargs):
        for key in self.rules:
            self.rules[key] = [rule for rule in self.rules[key] if rule.id != ids[0]]
        return _response(200)

    def _post_user_group_quota_policies_file_systems(
        self, policy_names, member_names, **kwargs
    ):
        policy = self._policy(policy_names[0])
        file_system = self._file_system(member_names[0])
        if policy is None or file_system is None:
            return _response(400, message=NO_FILE_SYSTEM)
        if [members for members in self.members.values() if file_system in members]:
            return _response(400, message=HAS_A_POLICY)
        self.members[policy.id].append(file_system)
        return _response(200)

    def _delete_user_group_quota_policies_file_systems(
        self, policy_names, member_names, **kwargs
    ):
        policy = self._policy(policy_names[0])
        file_system = self._file_system(member_names[0])
        if policy is None or file_system not in self.members[policy.id]:
            return _response(400, message=NO_FILE_SYSTEM)
        self.members[policy.id].remove(file_system)
        return _response(200)


def _task(array, check_mode=False, **params):
    """Run a task against the stand-in array; returns the module and what
    stood in for get_system."""
    module = _module(_base_params(**params), check_mode)
    with ExitStack() as stack:
        for model in SDK_MODELS:
            stack.enter_context(patch(MODULE + "." + model, side_effect=_Body))
        stand_ins = _run(module, array.blade)
    return module, stand_ins["get_system"]


P1 = (True, [1001], ["fsA"])
P2 = (True, [2002], ["fsB"])
UNTOUCHED = {"p1": P1, "p2": P2}
# options of a task that change a policy, and what p1 holds after them
CHANGES = [
    ({"enabled": False}, (False, [1001], ["fsA"])),
    ({"rules": []}, (True, [], ["fsA"])),
    ({"file_systems": []}, (True, [1001], [])),
    ({"file_systems": ["fsA", "fsC"]}, (True, [1001], ["fsA", "fsC"])),
    ({"rules": [], "file_systems": [], "enabled": False}, (False, [], [])),
]


class TestPresentActsOnThePolicyOfTheTask:
    """A task that changes a quota policy changes the policy it names."""

    def test_module_runs_with_the_name_helpers_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        for helper in ("absent_unless_one_object_name", "one_object_name"):
            assert getattr(sys.modules[MODULE], helper) is getattr(real_common, helper)

    # ---- name

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("options, after", CHANGES + [({"rename": "p9"}, P1)])
    @pytest.mark.parametrize(
        "name, returned",
        [("p1,p2", "p2"), ("p2,p1", "p1"), ("p1, p2", "p2"), ("p1,p2,", "p2")],
    )
    def test_list_of_names_changes_none_of_its_policies(
        self, name, returned, options, after, check_mode
    ):
        """The array answers a list with its policies, the first of which
        is not the one the task names."""
        array = _QuotaArray()
        module, login = _task(array, check_mode, name=name, **options)
        assert _failure(module) == (
            "Quota policy {0} was returned for the name {1!r}, which is not "
            "the name of one policy: the array reads a comma as a separator "
            "of names. Nothing was changed.".format(returned, name)
        )
        assert array.blade.mock_calls == [
            call.get_fleets(),
            call.get_user_group_quota_policies(names=[name]),
        ]
        assert array.holds() == UNTOUCHED

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("options, after", CHANGES)
    @pytest.mark.parametrize("name", ["p1", "P1", " p1 ", "p1,", ",p1"])
    def test_one_name_changes_that_policy_as_before(
        self, name, options, after, check_mode
    ):
        """Unchanged: letter case, white space and a comma before or after
        one name still address that policy, under the name the array has."""
        array = _QuotaArray()
        module, login = _task(array, check_mode, name=name, **options)
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True
        assert array.holds() == (UNTOUCHED if check_mode else {"p1": after, "p2": P2})
        for request in array.blade.mock_calls:
            if request[0] in WRITE_METHODS:
                names = request[2].get("names") or request[2].get("policy_names")
                assert names in (["p1"], None)

    @pytest.mark.parametrize("name", ["p*", "p1*", "*", "p1,gone", "gone,gone2"])
    def test_name_the_array_finds_no_policy_for_is_left_to_the_create(self, name):
        """Unchanged: such a read is refused, so the task goes on to create
        the policy and the array refuses the name."""
        array = _QuotaArray()
        module, login = _task(array, name=name, enabled=False)
        assert _failure(module) == (
            "Failed to create quota policy {0}. Error: {1}".format(name, BAD_NAME)
        )
        assert array.holds() == UNTOUCHED

    # ---- rename

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("name", ["gone", "p1"])
    @pytest.mark.parametrize(
        "rename", ["p2,", ",p2", "p1,p2", "p*", "*", "realm1::p*", "realm1,realm2::p2"]
    )
    def test_new_name_that_is_a_list_or_a_pattern_is_refused_before_the_login(
        self, rename, name, check_mode
    ):
        array = _QuotaArray()
        module, login = _task(
            array, check_mode, name=name, rename=rename, enabled=False, rules=[]
        )
        assert _failure(module) == (
            "Cannot rename quota policy {0} to {1}: the new name is not the "
            "name of one policy. The array reads a comma as a separator of "
            "names and * as a pattern.".format(name, rename)
        )
        login.assert_not_called()
        assert array.blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("rename", ["p2", "P2", " p2 "])
    def test_rename_of_an_earlier_run_is_still_taken_as_applied(
        self, rename, check_mode
    ):
        """Unchanged: the policy called name is gone and one policy has the
        new name, so the options are applied to that policy."""
        array = _QuotaArray()
        module, login = _task(
            array, check_mode, name="gone", rename=rename, enabled=False
        )
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True
        after = dict(UNTOUCHED, p2=(False, [2002], ["fsB"]))
        assert array.holds() == (UNTOUCHED if check_mode else after)

    @pytest.mark.parametrize("rename", ["p2,", "p*"])
    def test_removal_does_not_look_at_the_new_name(self, rename):
        array = _QuotaArray()
        array.members["p1-id"] = []
        module, login = _task(array, name="p1", rename=rename, state="absent")
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        assert sorted(array.holds()) == ["p2"]

    # ---- file_systems

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "entries, reason",
        [
            (["fsA,fsC"], "comma"),
            (["fsA,"], "comma"),
            (["fs*"], "comma"),
            (["fsC", "*"], "comma"),
            ([""], "empty"),
            (["fsA", "  "], "empty"),
            (["realm1::"], "empty"),
            (["::fsA"], "empty"),
            (["realm1,realm2::fsA"], "comma"),
            (["fsA\nfsC"], "control"),
        ],
    )
    def test_entry_that_is_no_name_is_refused_before_the_login(
        self, entries, reason, check_mode
    ):
        array = _QuotaArray()
        module, login = _task(array, check_mode, name="p1", file_systems=entries)
        bad = entries[-1]
        assert _failure(module) == (
            "file_systems entry {0!r} is not the name of one file system: {1}. "
            "Give each file system as an entry of its own.".format(
                bad,
                {
                    "comma": "the array reads a comma as a separator of names "
                    "and * as a pattern",
                    "empty": "no file system and no realm has an empty name",
                    "control": "it holds a control character",
                }[reason],
            )
        )
        login.assert_not_called()
        assert array.blade.mock_calls == []

    @pytest.mark.parametrize("entries", [["fsA,fsC"], ["fs*"], [""]])
    def test_removal_does_not_look_at_the_file_systems(self, entries):
        array = _QuotaArray()
        module, login = _task(array, name="p1", file_systems=entries, state="absent")
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        assert sorted(array.holds()) == ["p2"]

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("entries", [[" fsA "], ["fsA", " fsA "], ["\tfsA"]])
    def test_padded_entry_is_the_file_system_that_is_attached(
        self, entries, check_mode
    ):
        """The array ignores white space around a name: nothing to attach,
        and the file system is not detached."""
        array = _QuotaArray()
        module, login = _task(array, check_mode, name="p1", file_systems=entries)
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False
        assert array.written() == []
        array.blade.get_file_systems_user_group_quota_policies.assert_not_called()
        assert array.holds() == UNTOUCHED

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_padded_entry_is_attached_under_its_name(self, check_mode):
        array = _QuotaArray()
        module, login = _task(
            array, check_mode, name="p1", file_systems=[" fsA ", " fsC "]
        )
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True
        array.blade.get_file_systems_user_group_quota_policies.assert_called_once_with(
            member_names=["fsC"]
        )
        if check_mode:
            assert array.written() == []
            return
        assert array.written() == ["post_user_group_quota_policies_file_systems"]
        array.blade.post_user_group_quota_policies_file_systems.assert_called_once_with(
            policy_names=["p1"], member_names=["fsC"]
        )
        assert array.holds() == {"p1": (True, [1001], ["fsA", "fsC"]), "p2": P2}

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_empty_lists_still_clear_the_policy_of_the_task_only(self, check_mode):
        """Unchanged, as documented: rules and file_systems are the complete
        lists, so an empty list removes every rule and every attachment of
        the policy, and an option that is left out changes nothing."""
        array = _QuotaArray()
        module, login = _task(array, check_mode, name="p1", rules=[], file_systems=[])
        assert module.exit_json.call_args[1]["changed"] is True
        assert array.holds() == (
            UNTOUCHED if check_mode else {"p1": (True, [], []), "p2": P2}
        )
        left_out = _QuotaArray()
        module, login = _task(left_out, check_mode, name="p1")
        assert module.exit_json.call_args[1]["changed"] is False
        assert left_out.holds() == UNTOUCHED

    # ---- create

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "entries, taken, other", [(["fsB"], "fsB", "p2"), (["fsC", "fsA"], "fsA", "p1")]
    )
    def test_create_fails_before_anything_is_written_for_a_claimed_file_system(
        self, entries, taken, other, check_mode
    ):
        """Check mode used to report a change, and a real run created the
        policy before it failed."""
        array = _QuotaArray()
        module, login = _task(
            array,
            check_mode,
            name="p3",
            rules=[_rule_param("user", "1G", id=1)],
            file_systems=entries,
        )
        assert _failure(module) == (
            "File system {0} is already attached to quota policy {1}; a file "
            "system can have only one quota policy.".format(taken, other)
        )
        assert array.written() == []
        assert array.holds() == UNTOUCHED

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_create_fails_before_anything_is_written_for_a_missing_file_system(
        self, check_mode
    ):
        array = _QuotaArray()
        module, login = _task(array, check_mode, name="p3", file_systems=["nofs"])
        assert _failure(module) == (
            "Failed to get the quota policy of file system nofs. Error: "
            + NO_FILE_SYSTEM
        )
        assert array.written() == []
        assert array.holds() == UNTOUCHED

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_create_reads_the_file_systems_once_and_then_writes(self, check_mode):
        array = _QuotaArray()
        module, login = _task(
            array,
            check_mode,
            name="p3",
            rules=[_rule_param("user", "1G", id=7)],
            file_systems=["fsC"],
        )
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True
        requests = [request[0] for request in array.blade.mock_calls]
        assert requests[:3] == [
            "get_fleets",
            "get_user_group_quota_policies",
            "get_file_systems_user_group_quota_policies",
        ]
        assert requests.count("get_file_systems_user_group_quota_policies") == 1
        if check_mode:
            assert array.written() == []
            assert array.holds() == UNTOUCHED
            return
        assert array.written() == [
            "post_user_group_quota_policies",
            "post_user_group_quota_policies_rules",
            "post_user_group_quota_policies_file_systems",
        ]
        assert array.holds() == dict(UNTOUCHED, p3=(True, [7], ["fsC"]))

    def test_create_attach_refusal_still_says_that_the_policy_was_created(self):
        """Unchanged: what only the array can refuse is reported after the
        policy was created, with what to do about it."""
        array = _QuotaArray()
        array.blade.post_user_group_quota_policies_file_systems.side_effect = None
        array.blade.post_user_group_quota_policies_file_systems.return_value = (
            _response(400, message="refused")
        )
        module, login = _task(array, name="p3", file_systems=["fsC"])
        assert _failure(module) == (
            "Failed to attach quota policy p3 to file system fsC. Error: "
            "refused The policy was created; fix the attachment and re-run."
        )

    def test_options_say_which_names_are_refused(self):
        text = " ".join(sys.modules[MODULE].DOCUMENTATION.split())
        assert "a name that lists several names fails the task" in text
        assert "A new name that holds a comma or a C(*)" in text
        assert "An entry that is empty or holds a comma or a C(*)" in text
        assert "Blanks around an entry are ignored" in text
