# Copyright: (c) 2026, Everpure Ansible Team <pure-ansible-team@everpuredata.com>
# GNU General Public License v3.0+ (see COPYING.GPLv3 or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Unit tests for purefb_telemetry_policy module."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import importlib
import sys
import multiprocessing
import ctypes
from contextlib import ExitStack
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

from plugins.modules.purefb_telemetry_policy import (
    main,
    _context_kwargs,
    _resolution_to_ms,
    _ms_to_human,
    _normalise_collection,
    _desired_rules,
    _rule_changes,
    _rule_index,
    _rule_selector,
    _policy_to_dict,
)

MODULE = "plugins.modules.purefb_telemetry_policy"
ARRAY = "flashblade1"
DEVICE = "_device_perf_metrics"
FS_SPACE = "_fs_space_metrics"
BUCKET_SPACE = "_bucket_space_metrics"
PURE1 = "_internal_pure1_policy"
# What the array says for a policy it does not hold, for a read it refuses
# and for a request whose context names no array of the fleet.
NOT_FOUND = "Telemetry Metrics Policy does not exist."
REFUSED = "Operation not permitted."
NOT_IN_FLEET = "Cannot find array in fleet"
LIST_OR_PATTERN = (
    "name {0!r} is not the name of one object: the array reads a comma as a "
    "separator of names and * as a pattern. Nothing was removed."
)
EMPTY_NAME = (
    "name {0!r} is not the name of one object: it is empty. Nothing was removed."
)
# the refusal of a task that creates or changes a policy
NO_POLICY_NAME = (
    "{0} must be the name of one telemetry metrics policy: {1!r} is empty or "
    "holds a comma, * or a control character."
)
WRITES = (
    "post_telemetry_metrics_policies",
    "patch_telemetry_metrics_policies",
    "delete_telemetry_metrics_policies",
    "post_telemetry_metrics_policies_rules",
    "patch_telemetry_metrics_policies_rules",
    "delete_telemetry_metrics_policies_rules",
)


def _error_message(response, default="Unknown error"):
    """What get_error_message of module_utils returns for a response."""
    for error in getattr(response, "errors", None) or []:
        if getattr(error, "message", None):
            return error.message
    return default


@pytest.fixture(autouse=True)
def messages_of_the_collection():
    """Give the module the functions that word a refused request.

    The module imports them from module_utils, which this file replaces with
    a stand-in. A test that wants another message patches it itself.
    """
    common = importlib.import_module("plugins.module_utils.common")
    with patch(MODULE + ".get_error_message", side_effect=_error_message), patch(
        MODULE + ".context_not_in_fleet", common.context_not_in_fleet, create=True
    ):
        yield


def _ref(name):
    ref = Mock(spec=["name"])
    ref.name = name
    return ref


def _collection(name, default, supported):
    item = Mock(spec=["name", "default_resolution", "supported_resolutions"])
    item.name = name
    item.default_resolution = default
    item.supported_resolutions = supported
    return item


def _collections():
    return [
        _collection(DEVICE, 30000, [30000, 300000, 1800000, 7200000, 86400000]),
        _collection(FS_SPACE, 300000, [300000]),
        _collection(BUCKET_SPACE, 300000, [300000]),
    ]


def _rule(name, collection, resolution, with_id=True):
    """A rule as the array reports it: <policy>.<index> name, index and id."""
    spec = ["name", "collection", "resolution", "index"]
    if with_id:
        spec.append("id")
    rule = Mock(spec=spec)
    rule.name = name
    rule.collection = _ref(collection)
    rule.resolution = resolution
    rule.index = int(name.rsplit(".", 1)[1])
    if with_id:
        rule.id = "id-" + name
    return rule


def _three_rules(name="pol1", with_id=True):
    return [
        _rule(name + ".1", FS_SPACE, 300000, with_id),
        _rule(name + ".2", DEVICE, 30000, with_id),
        _rule(name + ".3", BUCKET_SPACE, 300000, with_id),
    ]


def _policy(name="pol1", targets=("tgt1",), rules=None, enabled=True, version="v1"):
    policy = Mock(spec=["name", "enabled", "targets", "rules", "version"])
    policy.name = name
    policy.enabled = enabled
    policy.targets = [_ref(target) for target in targets]
    if rules is None:
        rules = [
            _rule(name + ".1", DEVICE, 30000),
            _rule(name + ".2", FS_SPACE, 300000),
        ]
    policy.rules = rules
    policy.version = version
    return policy


def _response(status=200, items=None, message=None):
    response = Mock()
    response.status_code = status
    response.items = items or []
    response.errors = []
    if message is not None:
        error = Mock(spec=["message"])
        error.message = message
        response.errors = [error]
    return response


def _missing():
    """The answer of the array for a policy it does not hold."""
    return _response(status=400, message=NOT_FOUND)


def _member(policy_name, array=ARRAY):
    member = Mock(spec=["member", "policy"])
    member.member = _ref(array)
    member.policy = _ref(policy_name)
    return member


def _blade(policies=(), collections=None, members=(ARRAY,)):
    blade = Mock()
    blade.get_versions.return_value.items = ["2.30"]
    by_name = dict((policy.name.lower(), policy) for policy in policies)

    def get_policies(**kwargs):
        # As the array reads names: a comma separates names, an empty entry
        # is dropped, letter case and white space around a name do not
        # count, * is no pattern and one missing name refuses the request.
        wanted = [
            part.strip().lower()
            for name in kwargs["names"]
            for part in name.split(",")
            if part.strip()
        ]
        if wanted and not [name for name in wanted if name not in by_name]:
            return _response(items=[by_name[name] for name in wanted])
        return _missing()

    blade.get_telemetry_metrics_policies.side_effect = get_policies
    blade.get_telemetry_metrics_collections.return_value = _response(
        items=collections if collections is not None else _collections()
    )
    blade.get_telemetry_metrics_policies_arrays.return_value = _response(
        items=[_member("pol1", array) for array in members]
    )
    blade.get_arrays.return_value = _response(items=[_ref(ARRAY)])
    for method in (
        "post_telemetry_metrics_policies",
        "patch_telemetry_metrics_policies",
        "delete_telemetry_metrics_policies",
        "post_telemetry_metrics_policies_rules",
        "patch_telemetry_metrics_policies_rules",
        "delete_telemetry_metrics_policies_rules",
    ):
        getattr(blade, method).return_value = _response()
    return blade


def _base_params(**overrides):
    params = {
        "name": "pol1",
        "state": "present",
        "targets": None,
        "rules": None,
        "arrays": None,
        "rename": None,
        "force": False,
        "context": "",
    }
    params.update(overrides)
    return params


def _run_main(params, blade, check_mode=False, version_ok=True):
    """Run main() with AnsibleModule, get_system and LooseVersion patched."""
    module = Mock()
    module.exit_json = Mock(side_effect=SystemExit)
    module.fail_json = Mock(side_effect=SystemExit)
    module.params = params
    module.check_mode = check_mode
    with ExitStack() as stack:
        stack.enter_context(patch(MODULE + ".AnsibleModule", return_value=module))
        module.get_system = stack.enter_context(
            patch(MODULE + ".get_system", return_value=blade)
        )
        stack.enter_context(patch(MODULE + ".HAS_PYPURECLIENT", True))
        loose = stack.enter_context(patch(MODULE + ".LooseVersion"))
        loose.return_value.__gt__ = Mock(return_value=not version_ok)
        try:
            main()
        except SystemExit:
            pass
    return module


def _failing_module(params=None):
    module = Mock()
    module.fail_json = Mock(side_effect=SystemExit)
    module.params = params or _base_params()
    return module


class TestPurefbTelemetryPolicyHelpers:
    """Pure helper functions."""

    def test_context_kwargs(self):
        module = Mock()
        module.params = {"context": ""}
        assert _context_kwargs(module) == {}
        module.params = {"context": "peer1"}
        assert _context_kwargs(module) == {"context_names": ["peer1"]}

    def test_resolution_to_ms_accepts_ms_and_suffixes(self):
        assert _resolution_to_ms(30000) == 30000
        assert _resolution_to_ms("30000") == 30000
        assert _resolution_to_ms("500ms") == 500
        assert _resolution_to_ms("30s") == 30000
        assert _resolution_to_ms("5m") == 300000
        assert _resolution_to_ms(" 2H ") == 7200000
        assert _resolution_to_ms("1d") == 86400000

    def test_resolution_to_ms_rejects_garbage(self):
        for value in ("abc", "30x", "", True, "1.5m"):
            with pytest.raises(ValueError):
                _resolution_to_ms(value)

    def test_ms_to_human(self):
        assert _ms_to_human(30000) == "30000 (30s)"
        assert _ms_to_human(300000) == "300000 (5m)"
        assert _ms_to_human(1800000) == "1800000 (30m)"
        assert _ms_to_human(3600000) == "3600000 (1h)"
        assert _ms_to_human(86400000) == "86400000 (1d)"
        assert _ms_to_human(1500) == "1500"

    def test_normalise_collection_accepts_both_spellings(self):
        collections = dict((item.name, item) for item in _collections())
        assert _normalise_collection(DEVICE, collections) == DEVICE
        assert _normalise_collection("device_perf_metrics", collections) == DEVICE
        assert _normalise_collection("nope", collections) is None

    def test_desired_rules_resolves_names_and_defaults(self):
        module = _failing_module(
            _base_params(
                rules=[
                    {"collection": "device_perf_metrics", "resolution": "30s"},
                    {"collection": FS_SPACE, "resolution": None},
                ]
            )
        )
        collections = dict((item.name, item) for item in _collections())
        assert _desired_rules(module, collections) == {DEVICE: 30000, FS_SPACE: 300000}
        module.fail_json.assert_not_called()

    def test_desired_rules_unknown_collection_fails(self):
        module = _failing_module(
            _base_params(rules=[{"collection": "nothing", "resolution": None}])
        )
        collections = dict((item.name, item) for item in _collections())
        with pytest.raises(SystemExit):
            _desired_rules(module, collections)
        assert (
            "Unknown telemetry metrics collection"
            in module.fail_json.call_args[1]["msg"]
        )

    def test_desired_rules_unsupported_resolution_fails(self):
        module = _failing_module(
            _base_params(rules=[{"collection": FS_SPACE, "resolution": "30s"}])
        )
        collections = dict((item.name, item) for item in _collections())
        with pytest.raises(SystemExit):
            _desired_rules(module, collections)
        msg = module.fail_json.call_args[1]["msg"]
        assert "not supported by collection _fs_space_metrics" in msg
        assert "300000 (5m)" in msg

    def test_desired_rules_duplicate_collection_fails(self):
        module = _failing_module(
            _base_params(
                rules=[
                    {"collection": DEVICE, "resolution": "30s"},
                    {"collection": "device_perf_metrics", "resolution": "5m"},
                ]
            )
        )
        collections = dict((item.name, item) for item in _collections())
        with pytest.raises(SystemExit):
            _desired_rules(module, collections)
        assert "more than once" in module.fail_json.call_args[1]["msg"]

    def test_desired_rules_bad_resolution_format_fails(self):
        module = _failing_module(
            _base_params(rules=[{"collection": DEVICE, "resolution": "soon"}])
        )
        collections = dict((item.name, item) for item in _collections())
        with pytest.raises(SystemExit):
            _desired_rules(module, collections)
        assert "Invalid resolution" in module.fail_json.call_args[1]["msg"]

    def test_rule_changes_diffs_by_collection(self):
        policy = _policy()
        to_delete, to_patch, to_add = _rule_changes(
            policy, {DEVICE: 300000, BUCKET_SPACE: 300000}
        )
        assert [rule.name for rule in to_delete] == ["pol1.2"]
        assert [(rule.name, ms) for rule, ms in to_patch] == [("pol1.1", 300000)]
        assert to_add == [(BUCKET_SPACE, 300000)]

    def test_rule_changes_deletes_highest_index_first(self):
        policy = _policy(rules=_three_rules())
        to_delete, to_patch, to_add = _rule_changes(policy, {DEVICE: 300000})
        assert [rule.name for rule in to_delete] == ["pol1.3", "pol1.1"]
        assert [(rule.name, ms) for rule, ms in to_patch] == [("pol1.2", 300000)]
        assert to_add == []

    def test_rule_index_and_selector(self):
        rule = _rule("pol1.3", DEVICE, 30000)
        assert _rule_index(rule) == 3
        assert _rule_selector(rule) == {"ids": ["id-pol1.3"]}
        unnumbered = _rule("pol1.2", DEVICE, 30000, with_id=False)
        assert _rule_selector(unnumbered) == {"names": ["pol1.2"]}
        assert _rule_index(Mock(spec=["name"])) == 0

    def test_rule_changes_no_diff(self):
        assert _rule_changes(_policy(), {DEVICE: 30000, FS_SPACE: 300000}) == (
            [],
            [],
            [],
        )

    def test_policy_to_dict(self):
        result = _policy_to_dict(_policy(), [ARRAY])
        assert result == {
            "name": "pol1",
            "enabled": True,
            "targets": ["tgt1"],
            "rules": [
                {"collection": DEVICE, "resolution": 30000},
                {"collection": FS_SPACE, "resolution": 300000},
            ],
            "arrays": [ARRAY],
            "version": "v1",
        }
        assert _policy_to_dict(None, []) is None


class TestPurefbTelemetryPolicyMain:
    """main() flows."""

    def test_version_gate_fails(self):
        blade = _blade()
        module = _run_main(_base_params(targets=["tgt1"]), blade, version_ok=False)
        module.fail_json.assert_called_once()
        assert "2.29" in module.fail_json.call_args[1]["msg"]
        blade.get_telemetry_metrics_collections.assert_not_called()

    def test_empty_targets_rejected(self):
        blade = _blade()
        module = _run_main(_base_params(targets=[]), blade)
        module.fail_json.assert_called_once()
        assert "cannot be empty" in module.fail_json.call_args[1]["msg"]
        blade.get_telemetry_metrics_policies.assert_not_called()

    # ---------------- create ----------------

    def test_create_policy_with_rules(self):
        blade = _blade()
        params = _base_params(
            targets=["tgt1"],
            rules=[
                {"collection": "device_perf_metrics", "resolution": "30s"},
                {"collection": FS_SPACE, "resolution": None},
            ],
        )

        def created(**kwargs):
            by_name = {"pol1": _policy()}
            found = [by_name[name] for name in kwargs["names"] if name in by_name]
            return _response(items=found) if found else _missing()

        # first lookup: missing; after the POST the policy exists
        blade.get_telemetry_metrics_policies.side_effect = [
            _missing(),
            created(names=["pol1"]),
        ]
        module = _run_main(params, blade)

        blade.post_telemetry_metrics_policies.assert_called_once()
        post_kwargs = blade.post_telemetry_metrics_policies.call_args[1]
        assert post_kwargs["names"] == ["pol1"]
        assert post_kwargs["attach_member_array_names"] == [ARRAY]
        assert blade.post_telemetry_metrics_policies_rules.call_count == 2
        rule_kwargs = [
            call[1]
            for call in blade.post_telemetry_metrics_policies_rules.call_args_list
        ]
        assert all(kw["policy_names"] == ["pol1"] for kw in rule_kwargs)
        blade.patch_telemetry_metrics_policies.assert_not_called()
        module.exit_json.assert_called_once()
        assert module.exit_json.call_args[1]["changed"] is True
        assert module.exit_json.call_args[1]["policy"]["name"] == "pol1"

    @patch(MODULE + ".TelemetryMetricsPolicyPost")
    def test_create_policy_with_arrays(self, mock_post_model):
        blade = _blade()
        blade.get_telemetry_metrics_policies.side_effect = [
            _missing(),
            _response(items=[_policy()]),
        ]
        params = _base_params(targets=["tgt1"], arrays=["fb-a", "fb-b"])
        module = _run_main(params, blade)

        post_kwargs = blade.post_telemetry_metrics_policies.call_args[1]
        assert post_kwargs["attach_member_array_names"] == ["fb-a", "fb-b"]
        blade.get_arrays.assert_not_called()
        # the body carries only the targets: policies are always enabled
        assert list(mock_post_model.call_args[1]) == ["targets"]
        blade.post_telemetry_metrics_policies_rules.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_create_default_array_lookup_uses_context(self):
        blade = _blade()
        blade.get_telemetry_metrics_policies.side_effect = [
            _missing(),
            _response(items=[_policy()]),
        ]
        module = _run_main(_base_params(targets=["tgt1"], context="peer1"), blade)
        blade.get_arrays.assert_called_once_with(context_names=["peer1"])
        post_kwargs = blade.post_telemetry_metrics_policies.call_args[1]
        assert post_kwargs["attach_member_array_names"] == [ARRAY]
        assert post_kwargs["context_names"] == ["peer1"]
        assert module.exit_json.call_args[1]["changed"] is True

    def test_create_policy_check_mode(self):
        blade = _blade()
        params = _base_params(
            targets=["tgt1"], rules=[{"collection": DEVICE, "resolution": "30s"}]
        )
        module = _run_main(params, blade, check_mode=True)
        blade.post_telemetry_metrics_policies.assert_not_called()
        blade.post_telemetry_metrics_policies_rules.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_create_requires_targets(self):
        blade = _blade()
        module = _run_main(_base_params(), blade)
        module.fail_json.assert_called_once()
        assert "targets is required" in module.fail_json.call_args[1]["msg"]
        blade.post_telemetry_metrics_policies.assert_not_called()

    def test_create_validates_rules_before_posting(self):
        blade = _blade()
        params = _base_params(
            targets=["tgt1"], rules=[{"collection": FS_SPACE, "resolution": "30s"}]
        )
        module = _run_main(params, blade)
        module.fail_json.assert_called_once()
        blade.post_telemetry_metrics_policies.assert_not_called()

    def test_create_api_error(self):
        blade = _blade()
        blade.post_telemetry_metrics_policies.return_value = _response(status=400)
        module = _run_main(_base_params(targets=["tgt1"]), blade)
        module.fail_json.assert_called_once()
        assert (
            "Failed to create telemetry metrics policy"
            in module.fail_json.call_args[1]["msg"]
        )

    def test_create_rule_api_error(self):
        blade = _blade()
        blade.post_telemetry_metrics_policies_rules.return_value = _response(status=400)
        params = _base_params(
            targets=["tgt1"], rules=[{"collection": DEVICE, "resolution": None}]
        )
        module = _run_main(params, blade)
        module.fail_json.assert_called_once()
        assert "Failed to add rule" in module.fail_json.call_args[1]["msg"]

    # ---------------- update ----------------

    def test_update_idempotent(self):
        blade = _blade(policies=[_policy()])
        params = _base_params(
            targets=["tgt1"],
            rules=[
                {"collection": "device_perf_metrics", "resolution": "30s"},
                {"collection": FS_SPACE, "resolution": "5m"},
            ],
            arrays=[ARRAY],
        )
        module = _run_main(params, blade)
        module.exit_json.assert_called_once()
        assert module.exit_json.call_args[1]["changed"] is False
        assert module.exit_json.call_args[1]["policy"]["arrays"] == [ARRAY]
        blade.patch_telemetry_metrics_policies.assert_not_called()
        blade.patch_telemetry_metrics_policies_rules.assert_not_called()
        blade.post_telemetry_metrics_policies_rules.assert_not_called()
        blade.delete_telemetry_metrics_policies_rules.assert_not_called()
        module.warn.assert_not_called()

    @patch(MODULE + ".TelemetryMetricsPolicyRulePatch")
    def test_update_resolution_patches_rule(self, mock_rule_patch):
        blade = _blade(policies=[_policy()])
        params = _base_params(
            rules=[
                {"collection": DEVICE, "resolution": "5m"},
                {"collection": FS_SPACE, "resolution": None},
            ]
        )
        module = _run_main(params, blade)
        blade.patch_telemetry_metrics_policies_rules.assert_called_once()
        patch_kwargs = blade.patch_telemetry_metrics_policies_rules.call_args[1]
        assert patch_kwargs["ids"] == ["id-pol1.1"]
        assert "names" not in patch_kwargs
        mock_rule_patch.assert_called_once_with(resolution=300000)
        blade.post_telemetry_metrics_policies_rules.assert_not_called()
        blade.delete_telemetry_metrics_policies_rules.assert_not_called()
        blade.patch_telemetry_metrics_policies.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_update_adds_and_removes_rules(self):
        blade = _blade(policies=[_policy()])
        params = _base_params(
            rules=[
                {"collection": DEVICE, "resolution": "30s"},
                {"collection": "bucket_space_metrics", "resolution": None},
            ]
        )
        module = _run_main(params, blade)
        blade.delete_telemetry_metrics_policies_rules.assert_called_once_with(
            ids=["id-pol1.2"]
        )
        blade.post_telemetry_metrics_policies_rules.assert_called_once()
        assert blade.post_telemetry_metrics_policies_rules.call_args[1][
            "policy_names"
        ] == ["pol1"]
        blade.patch_telemetry_metrics_policies_rules.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_update_empty_rules_removes_all_highest_index_first(self):
        blade = _blade(policies=[_policy(rules=_three_rules())])
        module = _run_main(_base_params(rules=[]), blade)
        deleted = [
            call[1]["ids"]
            for call in blade.delete_telemetry_metrics_policies_rules.call_args_list
        ]
        assert deleted == [["id-pol1.3"], ["id-pol1.2"], ["id-pol1.1"]]
        blade.patch_telemetry_metrics_policies_rules.assert_not_called()
        blade.post_telemetry_metrics_policies_rules.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_update_patches_before_deleting(self):
        # .1 fs_space, .2 device 30s, .3 bucket -> keep only device, at 5m
        blade = _blade(policies=[_policy(rules=_three_rules())])
        params = _base_params(rules=[{"collection": DEVICE, "resolution": "5m"}])
        module = _run_main(params, blade)
        rule_calls = [
            (call[0], call[2])
            for call in blade.method_calls
            if call[0].endswith("_telemetry_metrics_policies_rules")
        ]
        assert [method for method, kwargs in rule_calls] == [
            "patch_telemetry_metrics_policies_rules",
            "delete_telemetry_metrics_policies_rules",
            "delete_telemetry_metrics_policies_rules",
        ]
        assert rule_calls[0][1]["ids"] == ["id-pol1.2"]
        assert [kwargs["ids"] for method, kwargs in rule_calls[1:]] == [
            ["id-pol1.3"],
            ["id-pol1.1"],
        ]
        assert module.exit_json.call_args[1]["changed"] is True

    def test_update_rules_without_ids_use_names_highest_index_first(self):
        blade = _blade(policies=[_policy(rules=_three_rules(with_id=False))])
        params = _base_params(rules=[{"collection": DEVICE, "resolution": "5m"}])
        module = _run_main(params, blade)
        assert blade.patch_telemetry_metrics_policies_rules.call_args[1]["names"] == [
            "pol1.2"
        ]
        deleted = [
            call[1]["names"]
            for call in blade.delete_telemetry_metrics_policies_rules.call_args_list
        ]
        assert deleted == [["pol1.3"], ["pol1.1"]]
        assert module.exit_json.call_args[1]["changed"] is True

    def test_update_rule_delete_api_error(self):
        blade = _blade(policies=[_policy()])
        blade.delete_telemetry_metrics_policies_rules.return_value = _response(
            status=400
        )
        module = _run_main(_base_params(rules=[]), blade)
        module.fail_json.assert_called_once()
        assert "Failed to delete rule pol1.2" in module.fail_json.call_args[1]["msg"]
        assert blade.delete_telemetry_metrics_policies_rules.call_count == 1

    @patch(MODULE + ".TelemetryMetricsPolicyPatch")
    def test_update_targets_patches_with_version(self, mock_patch_model):
        blade = _blade(policies=[_policy()])
        module = _run_main(_base_params(targets=["tgt1", "tgt2"]), blade)
        blade.patch_telemetry_metrics_policies.assert_called_once()
        kwargs = blade.patch_telemetry_metrics_policies.call_args[1]
        assert kwargs["names"] == ["pol1"]
        assert kwargs["versions"] == ["v1"]
        assert list(mock_patch_model.call_args[1]) == ["targets"]
        assert len(mock_patch_model.call_args[1]["targets"]) == 2
        assert module.exit_json.call_args[1]["changed"] is True

    @patch(MODULE + ".TelemetryMetricsPolicyPatch")
    def test_update_rename(self, mock_patch_model):
        renamed = _policy(name="pol2")
        blade = _blade(policies=[_policy(), renamed])
        module = _run_main(_base_params(rename="pol2"), blade)
        assert mock_patch_model.call_args[1] == {"name": "pol2"}
        assert blade.patch_telemetry_metrics_policies.call_args[1]["names"] == ["pol1"]
        # the result is read back under the new name
        assert module.exit_json.call_args[1]["policy"]["name"] == "pol2"
        assert module.exit_json.call_args[1]["changed"] is True

    def test_update_rename_already_done_is_idempotent(self):
        blade = _blade(policies=[_policy(name="pol2")])
        module = _run_main(_base_params(rename="pol2"), blade)
        blade.patch_telemetry_metrics_policies.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False
        assert module.exit_json.call_args[1]["policy"]["name"] == "pol2"

    def test_rename_missing_policy_fails(self):
        blade = _blade()
        module = _run_main(_base_params(rename="pol2"), blade)
        module.fail_json.assert_called_once()
        assert "Cannot rename" in module.fail_json.call_args[1]["msg"]

    def test_update_check_mode(self):
        blade = _blade(policies=[_policy()])
        params = _base_params(
            targets=["tgt2"], rules=[{"collection": DEVICE, "resolution": "5m"}]
        )
        module = _run_main(params, blade, check_mode=True)
        blade.patch_telemetry_metrics_policies.assert_not_called()
        blade.patch_telemetry_metrics_policies_rules.assert_not_called()
        blade.delete_telemetry_metrics_policies_rules.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_update_rules_then_patch_refreshes_version(self):
        blade = _blade(policies=[_policy()])
        fresh = _policy(version="v2")
        blade.get_telemetry_metrics_policies.side_effect = [
            _response(items=[_policy()]),
            _response(items=[fresh]),
            _response(items=[fresh]),
        ]
        params = _base_params(
            targets=["tgt2"], rules=[{"collection": DEVICE, "resolution": "5m"}]
        )
        module = _run_main(params, blade)
        blade.delete_telemetry_metrics_policies_rules.assert_called_once()
        blade.patch_telemetry_metrics_policies_rules.assert_called_once()
        assert blade.patch_telemetry_metrics_policies.call_args[1]["versions"] == ["v2"]
        assert module.exit_json.call_args[1]["changed"] is True

    def test_update_concurrent_change_hint(self):
        blade = _blade(policies=[_policy()])
        blade.patch_telemetry_metrics_policies.return_value = _response(status=412)
        module = _run_main(_base_params(targets=["tgt2"]), blade)
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "Failed to update telemetry metrics policy pol1" in msg
        assert "re-run the task" in msg

    def test_update_concurrent_change_hint_on_400_message(self):
        blade = _blade(policies=[_policy()])
        blade.patch_telemetry_metrics_policies.return_value = _response(status=400)
        with patch(
            MODULE + ".get_error_message",
            return_value="rules may have been changed by other request(s)",
        ):
            module = _run_main(_base_params(targets=["tgt2"]), blade)
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "changed by other request(s)" in msg
        assert "re-run the task" in msg

    def test_update_api_error_without_hint(self):
        blade = _blade(policies=[_policy()])
        blade.patch_telemetry_metrics_policies.return_value = _response(status=400)
        with patch(MODULE + ".get_error_message", return_value="Invalid body"):
            module = _run_main(_base_params(targets=["tgt2"]), blade)
        msg = module.fail_json.call_args[1]["msg"]
        assert "Invalid body" in msg
        assert "re-run" not in msg

    def test_update_builtin_requires_force(self):
        builtin = _policy(name="fs_space_metrics")
        blade = _blade(policies=[builtin])
        module = _run_main(
            _base_params(name="fs_space_metrics", targets=["tgt2"]), blade
        )
        module.fail_json.assert_called_once()
        assert "force" in module.fail_json.call_args[1]["msg"]
        blade.patch_telemetry_metrics_policies.assert_not_called()

    def test_update_builtin_with_force(self):
        builtin = _policy(name="fs_space_metrics")
        blade = _blade(policies=[builtin])
        module = _run_main(
            _base_params(name="fs_space_metrics", targets=["tgt2"], force=True), blade
        )
        blade.patch_telemetry_metrics_policies.assert_called_once()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_update_builtin_unchanged_needs_no_force(self):
        builtin = _policy(name="fs_space_metrics")
        blade = _blade(policies=[builtin])
        module = _run_main(
            _base_params(name="fs_space_metrics", targets=["tgt1"]), blade
        )
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    def test_update_pure1_policy_refused(self):
        pure1 = _policy(name="_internal_pure1_policy")
        blade = _blade(policies=[pure1])
        module = _run_main(
            _base_params(name="_internal_pure1_policy", targets=["tgt2"], force=True),
            blade,
        )
        module.fail_json.assert_called_once()
        assert "system-managed" in module.fail_json.call_args[1]["msg"]

    def test_update_arrays_mismatch_warns(self):
        blade = _blade(policies=[_policy()])
        module = _run_main(_base_params(arrays=["other-array"]), blade)
        module.warn.assert_called_once()
        assert "array membership" in module.warn.call_args[0][0]
        assert module.exit_json.call_args[1]["changed"] is False

    # ---------------- delete ----------------

    def test_delete_detaches_members(self):
        blade = _blade(policies=[_policy()])
        module = _run_main(_base_params(state="absent"), blade)
        blade.delete_telemetry_metrics_policies.assert_called_once_with(
            names=["pol1"], detach_member_array_names=[ARRAY]
        )
        assert module.exit_json.call_args[1]["changed"] is True

    def test_delete_without_members(self):
        blade = _blade(policies=[_policy()], members=())
        module = _run_main(_base_params(state="absent"), blade)
        blade.delete_telemetry_metrics_policies.assert_called_once_with(names=["pol1"])
        assert module.exit_json.call_args[1]["changed"] is True

    def test_delete_with_context(self):
        blade = _blade(policies=[_policy()])
        module = _run_main(_base_params(state="absent", context="peer1"), blade)
        kwargs = blade.delete_telemetry_metrics_policies.call_args[1]
        assert kwargs["context_names"] == ["peer1"]
        assert blade.get_telemetry_metrics_policies.call_args[1]["context_names"] == [
            "peer1"
        ]
        assert module.exit_json.call_args[1]["changed"] is True

    def test_delete_absent_no_change(self):
        blade = _blade()
        module = _run_main(_base_params(state="absent"), blade)
        blade.delete_telemetry_metrics_policies.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    def test_delete_check_mode(self):
        blade = _blade(policies=[_policy()])
        module = _run_main(_base_params(state="absent"), blade, check_mode=True)
        blade.delete_telemetry_metrics_policies.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_delete_pure1_refused(self):
        pure1 = _policy(name="_internal_pure1_policy")
        blade = _blade(policies=[pure1])
        module = _run_main(
            _base_params(name="_internal_pure1_policy", state="absent", force=True),
            blade,
        )
        module.fail_json.assert_called_once()
        blade.delete_telemetry_metrics_policies.assert_not_called()

    def test_delete_builtin_requires_force(self):
        builtin = _policy(name="device_perf_metrics")
        blade = _blade(policies=[builtin])
        module = _run_main(
            _base_params(name="device_perf_metrics", state="absent"), blade
        )
        module.fail_json.assert_called_once()
        assert "force" in module.fail_json.call_args[1]["msg"]
        blade.delete_telemetry_metrics_policies.assert_not_called()

    def test_delete_builtin_with_force(self):
        builtin = _policy(name="device_perf_metrics")
        blade = _blade(policies=[builtin])
        module = _run_main(
            _base_params(name="device_perf_metrics", state="absent", force=True), blade
        )
        blade.delete_telemetry_metrics_policies.assert_called_once()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_delete_api_error(self):
        blade = _blade(policies=[_policy()])
        blade.delete_telemetry_metrics_policies.return_value = _response(status=400)
        module = _run_main(_base_params(state="absent"), blade)
        module.fail_json.assert_called_once()
        assert (
            "Failed to delete telemetry metrics policy"
            in module.fail_json.call_args[1]["msg"]
        )

    def test_members_lookup_error_fails(self):
        blade = _blade(policies=[_policy()])
        blade.get_telemetry_metrics_policies_arrays.return_value = _response(status=400)
        module = _run_main(_base_params(state="absent"), blade)
        module.fail_json.assert_called_once()
        assert "Failed to list arrays" in module.fail_json.call_args[1]["msg"]
        blade.delete_telemetry_metrics_policies.assert_not_called()

    def test_collections_lookup_error_fails(self):
        blade = _blade()
        blade.get_telemetry_metrics_collections.return_value = _response(status=400)
        module = _run_main(_base_params(targets=["tgt1"]), blade)
        module.fail_json.assert_called_once()
        assert "collections" in module.fail_json.call_args[1]["msg"]


def _requests(blade):
    """The requests a task sent to the array, as (method, keyword arguments)."""
    return [
        (name, kwargs)
        for name, args, kwargs in blade.mock_calls
        if name.startswith(("get_", "post_", "patch_", "delete_"))
    ]


def _no_write(blade):
    for method in WRITES:
        getattr(blade, method).assert_not_called()


class TestPurefbTelemetryPolicyRemovalName:
    """state=absent removes the one policy that the task names, or nothing."""

    def test_module_runs_with_the_name_helpers_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        for helper in (
            "absent_unless_one_object_name",
            "one_object_name",
            "same_object_name",
        ):
            assert getattr(sys.modules[MODULE], helper) is getattr(real_common, helper)

    @pytest.mark.parametrize("force", [False, True])
    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "name",
        [
            "pol1,pol2",
            "pol1,",
            ",pol1",
            "pol1, pol2",
            "fs_space_metrics,device_perf_metrics",
            "pol1,fs_space_metrics",
            "pol*",
            "pol1*",
            "*",
        ],
    )
    def test_list_or_pattern_removes_nothing(self, name, check_mode, force):
        blade = _blade(
            policies=[
                _policy(),
                _policy(name="pol2"),
                _policy(name="fs_space_metrics"),
                _policy(name="device_perf_metrics"),
            ]
        )
        module = _run_main(
            _base_params(name=name, state="absent", force=force), blade, check_mode
        )
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once_with(LIST_OR_PATTERN.format(name))
        module.get_system.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["", " ", "   "])
    def test_empty_name_removes_nothing(self, name, check_mode):
        blade = _blade(policies=[_policy()])
        module = _run_main(_base_params(name=name, state="absent"), blade, check_mode)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once_with(EMPTY_NAME.format(name))
        module.get_system.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_only_a_removing_task_is_settled_by_its_name(self, check_mode):
        """A task that creates or changes is refused, it is not ended ok."""
        blade = _blade(policies=[_policy(), _policy(name="pol2")])
        module = _run_main(
            _base_params(name="pol1,pol2", targets=["tgt1"]), blade, check_mode
        )
        module.warn.assert_not_called()
        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg=NO_POLICY_NAME.format("name", "pol1,pol2")
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["POL1", " pol1 ", "Pol1"])
    def test_other_spelling_is_removed_under_the_stored_name(self, name, check_mode):
        blade = _blade(policies=[_policy(), _policy(name="pol2")])
        module = _run_main(_base_params(name=name, state="absent"), blade, check_mode)
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        blade.get_telemetry_metrics_policies_arrays.assert_called_once_with(
            policy_names=["pol1"]
        )
        if check_mode:
            _no_write(blade)
        else:
            blade.delete_telemetry_metrics_policies.assert_called_once_with(
                names=["pol1"], detach_member_array_names=[ARRAY]
            )

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["pol9", "POL9", "realm1::pol1"])
    def test_missing_policy_is_unchanged_without_a_warning(self, name, check_mode):
        blade = _blade(policies=[_policy()])
        module = _run_main(_base_params(name=name, state="absent"), blade, check_mode)
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        _no_write(blade)


class TestPurefbTelemetryPolicyProtected:
    """The protected policies are recognised by the name the array stores."""

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "name",
        [
            "FS_SPACE_METRICS",
            " fs_space_metrics ",
            "Fs_Space_Metrics",
            "fs_space_metrics",
        ],
    )
    def test_delete_of_a_shipped_policy_needs_force(self, name, check_mode):
        blade = _blade(policies=[_policy(name="fs_space_metrics")])
        module = _run_main(_base_params(name=name, state="absent"), blade, check_mode)
        module.fail_json.assert_called_once_with(
            msg="Telemetry metrics policy fs_space_metrics matches a policy "
            "shipped with Purity//FB. Set force: true to modify or delete it."
        )
        module.exit_json.assert_not_called()
        _no_write(blade)

    @pytest.mark.parametrize("name", ["FS_SPACE_METRICS", " fs_space_metrics "])
    def test_forced_delete_of_a_shipped_policy_names_it_as_stored(self, name):
        blade = _blade(policies=[_policy(name="fs_space_metrics")], members=())
        module = _run_main(_base_params(name=name, state="absent", force=True), blade)
        module.fail_json.assert_not_called()
        blade.delete_telemetry_metrics_policies.assert_called_once_with(
            names=["fs_space_metrics"]
        )
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("force", [False, True])
    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "name", ["_INTERNAL_PURE1_POLICY", " _internal_pure1_policy ", PURE1]
    )
    def test_delete_of_the_pure1_policy_is_refused(self, name, check_mode, force):
        blade = _blade(policies=[_policy(name=PURE1)])
        module = _run_main(
            _base_params(name=name, state="absent", force=force), blade, check_mode
        )
        module.fail_json.assert_called_once_with(
            msg="Telemetry metrics policy _internal_pure1_policy is system-managed "
            "and cannot be modified or deleted."
        )
        module.exit_json.assert_not_called()
        _no_write(blade)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["FS_SPACE_METRICS", " fs_space_metrics "])
    def test_change_of_a_shipped_policy_needs_force(self, name, check_mode):
        blade = _blade(policies=[_policy(name="fs_space_metrics")])
        module = _run_main(_base_params(name=name, targets=["tgt2"]), blade, check_mode)
        module.fail_json.assert_called_once()
        assert "Set force: true" in module.fail_json.call_args[1]["msg"]
        _no_write(blade)

    @pytest.mark.parametrize(
        "name", ["_INTERNAL_PURE1_POLICY", " _internal_pure1_policy "]
    )
    def test_change_of_the_pure1_policy_is_refused(self, name):
        blade = _blade(policies=[_policy(name=PURE1)])
        module = _run_main(_base_params(name=name, targets=["tgt2"], force=True), blade)
        module.fail_json.assert_called_once()
        assert "system-managed" in module.fail_json.call_args[1]["msg"]
        _no_write(blade)

    def test_unchanged_shipped_policy_in_another_case_needs_no_force(self):
        blade = _blade(policies=[_policy(name="fs_space_metrics")])
        module = _run_main(
            _base_params(name="FS_SPACE_METRICS", targets=["tgt1"]), blade
        )
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    def test_own_policy_is_not_protected(self):
        """A name that only starts like a shipped one is no shipped policy."""
        blade = _blade(policies=[_policy(name="fs_space_metrics2")], members=())
        module = _run_main(
            _base_params(name="FS_SPACE_METRICS2", state="absent"), blade
        )
        module.fail_json.assert_not_called()
        blade.delete_telemetry_metrics_policies.assert_called_once_with(
            names=["fs_space_metrics2"]
        )


class TestPurefbTelemetryPolicyOneName:
    """A task that creates or changes a policy names one policy.

    The array reads a comma as a separator of names: the read of a list
    returns its first policy, the only one the guard for the protected
    policies would see, and the changes would go to the whole list.
    """

    def _four(self):
        return _blade(
            policies=[
                _policy(),
                _policy(name="pol2"),
                _policy(name="fs_space_metrics"),
                _policy(name=PURE1),
            ]
        )

    @pytest.mark.parametrize("force", [False, True])
    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "name",
        [
            "pol1,pol2",
            "pol1,",
            ",pol1",
            "pol1, pol2",
            "pol1,fs_space_metrics",
            "fs_space_metrics,pol1",
            "pol1," + PURE1,
            "pol1,nosuch",
            "pol*",
            "*",
            "",
            "  ",
            "pol1\npol2",
        ],
    )
    @pytest.mark.parametrize(
        "change",
        [
            {"targets": ["tgt2"]},
            {"rules": []},
            {"rules": [{"collection": BUCKET_SPACE, "resolution": None}]},
            {"rename": "pol3"},
        ],
    )
    def test_no_name_of_one_policy_is_refused_before_any_request(
        self, change, name, check_mode, force
    ):
        blade = self._four()
        module = _run_main(
            _base_params(name=name, force=force, **change), blade, check_mode
        )
        module.fail_json.assert_called_once_with(
            msg=NO_POLICY_NAME.format("name", name)
        )
        module.exit_json.assert_not_called()
        module.warn.assert_not_called()
        module.get_system.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("force", [False, True])
    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["pol1", "pol9"])
    @pytest.mark.parametrize(
        "rename",
        ["pol2,fs_space_metrics", "fs_space_metrics,pol2", "pol3,", "pol*", "  "],
    )
    def test_new_name_that_is_no_name_of_one_policy_is_refused(
        self, rename, name, check_mode, force
    ):
        blade = self._four()
        module = _run_main(
            _base_params(name=name, rename=rename, targets=["tgt2"], force=force),
            blade,
            check_mode,
        )
        module.fail_json.assert_called_once_with(
            msg=NO_POLICY_NAME.format("rename", rename)
        )
        module.get_system.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("rename", [None, ""])
    def test_no_new_name_is_no_rename(self, rename):
        blade = self._four()
        module = _run_main(_base_params(rename=rename, targets=["tgt1"]), blade)
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False
        _no_write(blade)

    @pytest.mark.parametrize("name", ["POL1", " pol1 "])
    def test_other_spelling_of_one_name_is_changed_as_before(self, name):
        """Letter case and blanks around a name are left to the array."""
        blade = self._four()
        module = _run_main(_base_params(name=name, targets=["tgt2"]), blade)
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True
        blade.patch_telemetry_metrics_policies.assert_called_once()
        assert blade.patch_telemetry_metrics_policies.call_args[1]["names"] == [name]


class TestPurefbTelemetryPolicyRemovalValues:
    """What decides nothing for a removal does not fail it."""

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_empty_targets_do_not_fail_a_removal_of_nothing(self, check_mode):
        blade = _blade()
        module = _run_main(_base_params(state="absent", targets=[]), blade, check_mode)
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        _no_write(blade)

    def test_empty_targets_do_not_fail_a_removal(self):
        blade = _blade(policies=[_policy()])
        module = _run_main(_base_params(state="absent", targets=[]), blade)
        module.fail_json.assert_not_called()
        blade.delete_telemetry_metrics_policies.assert_called_once_with(
            names=["pol1"], detach_member_array_names=[ARRAY]
        )
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_array_without_telemetry_policies_has_nothing_to_remove(self, check_mode):
        blade = _blade(policies=[_policy()])
        module = _run_main(
            _base_params(state="absent"), blade, check_mode, version_ok=False
        )
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        assert _requests(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_array_without_telemetry_policies_still_fails_a_create(self, check_mode):
        blade = _blade()
        module = _run_main(
            _base_params(targets=["tgt1"]), blade, check_mode, version_ok=False
        )
        module.fail_json.assert_called_once()
        assert "Minimum version required: 2.29" in module.fail_json.call_args[1]["msg"]
        assert _requests(blade) == []


class TestPurefbTelemetryPolicyRefusedRead:
    """A read the array refuses says nothing about the policy."""

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("state", ["absent", "present"])
    def test_refused_read_of_the_policy_fails(self, state, check_mode):
        blade = _blade(policies=[_policy()])
        blade.get_telemetry_metrics_policies.side_effect = None
        blade.get_telemetry_metrics_policies.return_value = _response(
            status=403, message=REFUSED
        )
        module = _run_main(
            _base_params(state=state, targets=["tgt1"]), blade, check_mode
        )
        module.fail_json.assert_called_once_with(
            msg="Failed to read telemetry metrics policy pol1. "
            "Error: Operation not permitted."
        )
        module.exit_json.assert_not_called()
        _no_write(blade)

    @pytest.mark.parametrize("state", ["absent", "present"])
    def test_refused_read_without_a_message_fails(self, state):
        blade = _blade(policies=[_policy()])
        blade.get_telemetry_metrics_policies.side_effect = None
        blade.get_telemetry_metrics_policies.return_value = _response(status=500)
        module = _run_main(_base_params(state=state, targets=["tgt1"]), blade)
        module.fail_json.assert_called_once_with(
            msg="Failed to read telemetry metrics policy pol1. Error: Unknown error"
        )
        _no_write(blade)

    def test_empty_answer_is_a_missing_policy(self):
        blade = _blade()
        blade.get_telemetry_metrics_policies.side_effect = None
        blade.get_telemetry_metrics_policies.return_value = _response(items=[])
        module = _run_main(_base_params(state="absent"), blade)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("state", ["absent", "present"])
    def test_context_that_is_not_in_the_fleet(self, state, check_mode):
        blade = _blade(policies=[_policy()])
        blade.get_telemetry_metrics_collections.return_value = _response(
            status=400, message=NOT_IN_FLEET
        )
        module = _run_main(
            _base_params(state=state, targets=["tgt1"], context="array9"),
            blade,
            check_mode,
        )
        module.fail_json.assert_called_once_with(
            msg="Array array9 named in context is not in the fleet. "
            "Error: Cannot find array in fleet"
        )
        module.exit_json.assert_not_called()
        blade.get_telemetry_metrics_policies.assert_not_called()
        _no_write(blade)

    def test_context_that_is_not_in_the_fleet_on_a_later_read(self):
        blade = _blade(policies=[_policy()])
        blade.get_telemetry_metrics_policies.side_effect = None
        blade.get_telemetry_metrics_policies.return_value = _response(
            status=400, message=NOT_IN_FLEET
        )
        module = _run_main(_base_params(state="absent", context="array9"), blade)
        module.fail_json.assert_called_once_with(
            msg="Array array9 named in context is not in the fleet. "
            "Error: Cannot find array in fleet"
        )
        _no_write(blade)

    def test_other_refusal_of_the_collections_keeps_its_message(self):
        blade = _blade()
        blade.get_telemetry_metrics_collections.return_value = _response(
            status=403, message=REFUSED
        )
        module = _run_main(_base_params(state="absent", context="array9"), blade)
        module.fail_json.assert_called_once_with(
            msg="Failed to list telemetry metrics collections. "
            "Error: Operation not permitted."
        )


class TestPurefbTelemetryPolicyContext:
    """Every request of a task goes to the array its context names."""

    def _flows(self):
        return [
            (_base_params(state="absent"), [_policy()]),
            (_base_params(state="absent", name="POL1"), [_policy()]),
            (
                _base_params(
                    targets=["tgt2"],
                    rename="pol2",
                    rules=[
                        {"collection": DEVICE, "resolution": "5m"},
                        {"collection": BUCKET_SPACE, "resolution": None},
                    ],
                ),
                [_policy()],
            ),
            (
                _base_params(
                    targets=["tgt1"],
                    rules=[{"collection": DEVICE, "resolution": None}],
                ),
                [],
            ),
        ]

    @pytest.mark.parametrize("context", ["", "array2"])
    def test_every_request_carries_the_context_or_none_does(self, context):
        for params, policies in self._flows():
            params["context"] = context
            blade = _blade(policies=policies)
            module = _run_main(params, blade)
            module.fail_json.assert_not_called()
            requests = _requests(blade)
            assert [name for name, kwargs in requests if name in WRITES]
            for name, kwargs in requests:
                if context:
                    assert kwargs.get("context_names") == [context], name
                else:
                    assert "context_names" not in kwargs, name
