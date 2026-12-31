# Copyright: (c) 2026, Everpure Ansible Team <pure-ansible-team@everpuredata.com>
# GNU General Public License v3.0+ (see COPYING.GPLv3 or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Unit tests for purefb_object_role module."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import fnmatch
import importlib
import sys
import multiprocessing
import ctypes
from contextlib import ExitStack
from types import SimpleNamespace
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

from plugins.modules.purefb_object_role import (
    main,
    _context_kwargs,
    _desired_policy_changes,
    _duration_to_ms,
    _policies_to_validate,
    _qualify_policy,
    _requested_policies,
    _role_facts,
)

MODULE = "plugins.modules.purefb_object_role"
ACCOUNT = "acme"
ROLE = "analytics"
FULL = "acme/analytics"
RACCOUNT = "realm1::acme"
RFULL = "realm1::acme/analytics"
READ = "pure:policy/object-read"
LIST = "pure:policy/object-list"
MISSING = "Object store account does not exist."
# what the array answers to a request for an array that is not in the fleet
NOT_IN_FLEET = "Cannot find array in fleet"
# the reasons the name check of the collection gives in its warning
LIST_OR_PATTERN = "the array reads a comma as a separator of names and * as a pattern"
EMPTY = "it is empty"
CONTROL_CHARACTER = "it holds a control character"
EMPTY_PART = "a part of the name is empty"


@pytest.fixture(autouse=True)
def fleet_message_of_the_collection():
    """Give the module the function that words a context outside the fleet.

    The module imports it from module_utils, which this file replaces with a
    stand-in. The function itself needs no client.
    """
    common = importlib.import_module("plugins.module_utils.common")
    with patch(MODULE + ".context_not_in_fleet", common.context_not_in_fleet):
        yield


def _base_params(**overrides):
    params = {
        "name": ROLE,
        "account": ACCOUNT,
        "state": "present",
        "max_session_duration": None,
        "access_policies": None,
        "remove_access_policies": None,
        "exclusive": False,
        "context": "",
    }
    params.update(overrides)
    return params


def _module(check_mode=False, **overrides):
    module = Mock()
    module.params = _base_params(**overrides)
    module.check_mode = check_mode
    module.exit_json = Mock(side_effect=SystemExit)
    module.fail_json = Mock(side_effect=SystemExit)
    return module


def _response(status=200, items=None):
    response = Mock()
    response.status_code = status
    response.items = items if items is not None else []
    response.errors = []
    return response


def _role(duration=3600000, account=ACCOUNT):
    role = Mock()
    role.name = account + "/" + ROLE
    role.account = Mock()
    role.account.name = account
    role.prn = "prn:pure:fb:test:role/" + account + "/" + ROLE
    role.max_session_duration = duration
    role.trusted_entities = []
    return role


def _link(policy):
    link = Mock()
    link.member = Mock()
    link.member.name = FULL
    link.policy = Mock()
    link.policy.name = policy
    return link


def _account_id(name):
    """One ID per account: the array resolves names without regard to case."""
    return "id-" + name.lower()


def _account(name, ids=True):
    """An object store account as the array returns it, in its own spelling."""
    account = Mock()
    account.id = _account_id(name) if ids else None
    account.name = name.lower()
    return account


def _policy(name, owners=None, ids=True):
    """An access policy as the array returns it.

    A built-in policy has an account reference without values. Any other
    policy belongs to the account its name starts with, unless owners says
    otherwise, and its account reference carries the ID and the name of
    that account. ids=False leaves the ID out of the reference.
    """
    policy = Mock()
    policy.name = name
    if owners and name in owners:
        owner = owners[name]
    elif name.startswith("pure:policy/"):
        owner = None
    else:
        owner = name.rpartition("/")[0]
    policy.account = Mock()
    policy.account.id = _account_id(owner) if owner and ids else None
    policy.account.name = owner.lower() if owner else None
    return policy


def _blade(
    role=None,
    attached=(),
    account=True,
    policies_valid=True,
    owners=None,
    ids=True,
    stored=(),
):
    """A client mock. stored lists policy names as the array spells them: a
    lookup in any other case answers with that spelling."""
    blade = Mock()
    spelling = {name.lower(): name for name in stored}
    blade.get_fleets.return_value = _response(400)

    def account_lookup(names, **kwargs):
        if not account:
            return _response(400)
        return _response(200, [_account(names[0], ids)])

    blade.get_object_store_accounts.side_effect = account_lookup
    if role is None:
        blade.get_object_store_roles.return_value = _response(400)
    else:
        blade.get_object_store_roles.return_value = _response(200, [role])
    blade.get_object_store_roles_object_store_access_policies.return_value = _response(
        200, [_link(policy) for policy in attached]
    )

    def lookup(names, **kwargs):
        if not policies_valid:
            return _response(400)
        return _response(
            200,
            [_policy(spelling.get(name.lower(), name), owners, ids) for name in names],
        )

    blade.get_object_store_access_policies.side_effect = lookup
    blade.post_object_store_roles.return_value = _response(200)
    blade.patch_object_store_roles.return_value = _response(200)
    blade.delete_object_store_roles.return_value = _response(200)
    blade.post_object_store_roles_object_store_access_policies.return_value = _response(
        200
    )
    blade.delete_object_store_roles_object_store_access_policies.return_value = (
        _response(200)
    )
    return blade


def _run_main(module, blade, gate_fails=False, has_sdk=True, error=MISSING):
    """Run main() with the module surroundings patched; returns the model mocks."""
    with ExitStack() as stack:
        stack.enter_context(patch(MODULE + ".AnsibleModule", return_value=module))
        stack.enter_context(patch(MODULE + ".get_system", return_value=blade))
        stack.enter_context(patch(MODULE + ".get_error_message", return_value=error))
        loose = stack.enter_context(patch(MODULE + ".LooseVersion"))
        role_model = stack.enter_context(patch(MODULE + ".ObjectStoreRole"))
        post_model = stack.enter_context(patch(MODULE + ".ObjectStoreRolePost"))
        stack.enter_context(patch(MODULE + ".HAS_PYPURECLIENT", has_sdk))
        loose.return_value.__gt__ = Mock(return_value=gate_fails)
        with pytest.raises(SystemExit):
            main()
    return role_model, post_model


class TestHelpers:
    """Helper-function unit tests"""

    def test_context_kwargs_empty_without_context(self):
        module = Mock()
        module.params = {"context": ""}
        assert _context_kwargs(module) == {}

    def test_context_kwargs_set(self):
        module = Mock()
        module.params = {"context": "peer1"}
        assert _context_kwargs(module) == {"context_names": ["peer1"]}

    @pytest.mark.parametrize(
        "value,expected",
        [
            ("1h", 3600000),
            ("2H", 7200000),
            ("90m", 5400000),
            ("3600s", 3600000),
            ("7200000", 7200000),
            (7200000, 7200000),
            ("12h", 43200000),
        ],
    )
    def test_duration_to_ms_accepts_units_and_milliseconds(self, value, expected):
        module = _module()
        assert _duration_to_ms(module, value) == expected
        module.fail_json.assert_not_called()

    @pytest.mark.parametrize("value", ["1d", "abc", "1.5h", "", "h"])
    def test_duration_to_ms_rejects_bad_format(self, value):
        module = _module()
        with pytest.raises(SystemExit):
            _duration_to_ms(module, value)
        assert "Invalid max_session_duration" in module.fail_json.call_args[1]["msg"]

    @pytest.mark.parametrize("value", ["30m", "13h", "3599999", "0"])
    def test_duration_to_ms_rejects_out_of_range(self, value):
        module = _module()
        with pytest.raises(SystemExit):
            _duration_to_ms(module, value)
        assert "between 1h and 12h" in module.fail_json.call_args[1]["msg"]

    def test_qualify_policy_passes_builtin_and_qualified_names(self):
        module = _module()
        assert _qualify_policy(module, READ) == READ
        assert _qualify_policy(module, "other/policy") == "other/policy"

    def test_qualify_policy_prefixes_bare_name_with_account(self):
        module = _module()
        assert _qualify_policy(module, "reports") == ACCOUNT + "/reports"

    def test_requested_policies_qualifies_and_dedupes(self):
        module = _module(
            remove_access_policies=["reports", READ, "reports", ACCOUNT + "/reports"]
        )
        assert _requested_policies(module, "remove_access_policies") == [
            ACCOUNT + "/reports",
            READ,
        ]

    def test_requested_policies_empty_when_unset(self):
        module = _module()
        assert _requested_policies(module, "access_policies") == []

    def test_policies_to_validate_adds_unattached_removals_only(self):
        module = _module(remove_access_policies=[READ, LIST])
        assert _policies_to_validate(module, [READ], [ACCOUNT + "/new"]) == [
            ACCOUNT + "/new",
            LIST,
        ]

    def test_policies_to_validate_without_removals(self):
        module = _module(access_policies=[READ])
        assert _policies_to_validate(module, [], [READ]) == [READ]

    def test_desired_policy_changes_additive_by_default(self):
        module = _module(access_policies=[READ, "reports"])
        to_attach, to_detach = _desired_policy_changes(module, [READ, LIST])
        assert to_attach == [ACCOUNT + "/reports"]
        assert to_detach == []

    def test_desired_policy_changes_exclusive_detaches_extras(self):
        module = _module(access_policies=[READ], exclusive=True)
        to_attach, to_detach = _desired_policy_changes(module, [READ, LIST])
        assert to_attach == []
        assert to_detach == [LIST]

    def test_desired_policy_changes_exclusive_without_wanted_detaches_all(self):
        module = _module(exclusive=True)
        to_attach, to_detach = _desired_policy_changes(module, [READ, LIST])
        assert to_attach == []
        assert to_detach == [READ, LIST]

    def test_desired_policy_changes_remove_only_when_attached(self):
        module = _module(remove_access_policies=[READ, LIST])
        to_attach, to_detach = _desired_policy_changes(module, [LIST])
        assert to_attach == []
        assert to_detach == [LIST]

    def test_desired_policy_changes_clash_fails(self):
        module = _module(access_policies=[READ], remove_access_policies=[READ])
        with pytest.raises(SystemExit):
            _desired_policy_changes(module, [])
        assert "both access_policies" in module.fail_json.call_args[1]["msg"]

    def test_role_facts_maps_fields(self):
        module = _module()
        role = _role(7200000)
        entity = Mock()
        entity.name = "idp1"
        role.trusted_entities = [entity]
        facts = _role_facts(module, role, [READ])
        assert facts == {
            "name": FULL,
            "account": ACCOUNT,
            "prn": "prn:pure:fb:test:role/" + FULL,
            "max_session_duration": 7200000,
            "trusted_entities": ["idp1"],
            "access_policies": [READ],
        }

    def test_role_facts_tolerates_missing_role(self):
        module = _module()
        facts = _role_facts(module, None, [])
        assert facts["name"] == FULL
        assert facts["account"] == ACCOUNT
        assert facts["trusted_entities"] == []


class TestPurefbObjectRole:
    """main() flows"""

    # ---------------- create ----------------

    def test_create_with_default_duration(self):
        module = _module()
        role = _role()
        blade = _blade(role=None)
        blade.get_object_store_roles.side_effect = [
            _response(400),
            _response(200, [role]),
        ]

        role_model, post_model = _run_main(module, blade)

        post_model.assert_called_once_with()
        blade.post_object_store_roles.assert_called_once()
        kwargs = blade.post_object_store_roles.call_args[1]
        assert kwargs["names"] == [FULL]
        assert kwargs["object_store_role"] is post_model.return_value
        assert "context_names" not in kwargs
        blade.post_object_store_roles_object_store_access_policies.assert_not_called()
        result = module.exit_json.call_args[1]
        assert result["changed"] is True
        assert result["role"]["name"] == FULL
        assert result["role"]["max_session_duration"] == 3600000
        assert result["role"]["access_policies"] == []

    def test_create_with_duration_policies_and_context(self):
        module = _module(
            max_session_duration="4h", access_policies=[READ, LIST], context="fb1"
        )
        role = _role(14400000)
        blade = _blade(role=None)
        blade.get_object_store_roles.side_effect = [
            _response(400),
            _response(200, [role]),
        ]
        blade.get_object_store_roles_object_store_access_policies.return_value = (
            _response(200, [_link(READ), _link(LIST)])
        )

        role_model, post_model = _run_main(module, blade)

        post_model.assert_called_once_with(max_session_duration=14400000)
        assert blade.post_object_store_roles.call_args[1]["context_names"] == ["fb1"]
        assert blade.get_object_store_access_policies.call_count == 2
        link_calls = (
            blade.post_object_store_roles_object_store_access_policies.call_args_list
        )
        assert [c[1]["policy_names"] for c in link_calls] == [[READ], [LIST]]
        assert all(c[1]["member_names"] == [FULL] for c in link_calls)
        assert all(c[1]["context_names"] == ["fb1"] for c in link_calls)
        result = module.exit_json.call_args[1]
        assert result["changed"] is True
        assert result["role"]["max_session_duration"] == 14400000
        assert result["role"]["access_policies"] == [READ, LIST]

    def test_create_check_mode_writes_nothing(self):
        module = _module(check_mode=True, access_policies=[READ])
        blade = _blade(role=None)

        _run_main(module, blade)

        blade.post_object_store_roles.assert_not_called()
        blade.post_object_store_roles_object_store_access_policies.assert_not_called()
        result = module.exit_json.call_args[1]
        assert result["changed"] is True
        assert result["role"]["name"] == FULL
        assert result["role"]["access_policies"] == [READ]

    def test_create_api_error_fails(self):
        module = _module()
        blade = _blade(role=None)
        blade.post_object_store_roles.return_value = _response(400)

        _run_main(module, blade)

        module.fail_json.assert_called_once()
        assert (
            "Failed to create object store role " + FULL
            in module.fail_json.call_args[1]["msg"]
        )

    def test_create_unknown_policy_fails_before_post(self):
        module = _module(access_policies=["pure:policy/no-such"])
        blade = _blade(role=None, policies_valid=False)

        _run_main(module, blade)

        blade.post_object_store_roles.assert_not_called()
        assert (
            "Access policy pure:policy/no-such does not exist"
            in module.fail_json.call_args[1]["msg"]
        )

    def test_create_with_unknown_remove_policy_creates_the_role(self):
        """A policy that does not exist is not attached: nothing to detach"""
        module = _module(remove_access_policies=["pure:policy/no-such"])
        blade = _blade(role=None, policies_valid=False)
        blade.get_object_store_roles.side_effect = [
            _response(400),
            _response(200, [_role()]),
        ]

        _run_main(module, blade)

        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        blade.get_object_store_access_policies.assert_called_once()
        blade.post_object_store_roles.assert_called_once()
        blade.delete_object_store_roles_object_store_access_policies.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_create_with_known_remove_policy_only_checks_it(self):
        module = _module(remove_access_policies=[LIST])
        blade = _blade(role=None)
        blade.get_object_store_roles.side_effect = [
            _response(400),
            _response(200, [_role()]),
        ]

        _run_main(module, blade)

        blade.get_object_store_access_policies.assert_called_once()
        assert blade.get_object_store_access_policies.call_args[1]["names"] == [LIST]
        blade.post_object_store_roles.assert_called_once()
        blade.delete_object_store_roles_object_store_access_policies.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_create_policy_clash_fails_before_post(self):
        module = _module(access_policies=[READ], remove_access_policies=[READ])
        blade = _blade(role=None)

        _run_main(module, blade)

        blade.post_object_store_roles.assert_not_called()
        blade.get_object_store_access_policies.assert_not_called()
        assert "both access_policies" in module.fail_json.call_args[1]["msg"]

    # ---------------- present on an existing role ----------------

    def test_present_idempotent(self):
        module = _module(max_session_duration="1h", access_policies=[READ])
        blade = _blade(role=_role(3600000), attached=[READ])

        _run_main(module, blade)

        blade.patch_object_store_roles.assert_not_called()
        blade.post_object_store_roles.assert_not_called()
        blade.post_object_store_roles_object_store_access_policies.assert_not_called()
        blade.delete_object_store_roles_object_store_access_policies.assert_not_called()
        result = module.exit_json.call_args[1]
        assert result["changed"] is False
        assert result["role"]["access_policies"] == [READ]

    def test_present_without_duration_leaves_it_alone(self):
        module = _module()
        blade = _blade(role=_role(7200000))

        _run_main(module, blade)

        blade.patch_object_store_roles.assert_not_called()
        result = module.exit_json.call_args[1]
        assert result["changed"] is False
        assert result["role"]["max_session_duration"] == 7200000

    def test_update_duration_patches_only_that_field(self):
        module = _module(max_session_duration="2h")
        blade = _blade(role=_role(3600000))
        blade.get_object_store_roles.side_effect = [
            _response(200, [_role(3600000)]),
            _response(200, [_role(7200000)]),
        ]

        role_model, post_model = _run_main(module, blade)

        role_model.assert_called_once_with(max_session_duration=7200000)
        blade.patch_object_store_roles.assert_called_once()
        kwargs = blade.patch_object_store_roles.call_args[1]
        assert kwargs["names"] == [FULL]
        assert kwargs["object_store_role"] is role_model.return_value
        result = module.exit_json.call_args[1]
        assert result["changed"] is True
        assert result["role"]["max_session_duration"] == 7200000

    def test_update_duration_check_mode(self):
        module = _module(check_mode=True, max_session_duration="7200000")
        blade = _blade(role=_role(3600000))

        _run_main(module, blade)

        blade.patch_object_store_roles.assert_not_called()
        result = module.exit_json.call_args[1]
        assert result["changed"] is True
        assert result["role"]["max_session_duration"] == 7200000

    def test_update_duration_api_error_fails(self):
        module = _module(max_session_duration="2h")
        blade = _blade(role=_role(3600000))
        blade.patch_object_store_roles.return_value = _response(400)

        _run_main(module, blade)

        module.fail_json.assert_called_once()
        assert (
            "Failed to update object store role " + FULL
            in module.fail_json.call_args[1]["msg"]
        )

    def test_attach_only_missing_policy(self):
        module = _module(access_policies=[READ, LIST])
        blade = _blade(role=_role(), attached=[READ])
        blade.get_object_store_roles_object_store_access_policies.side_effect = [
            _response(200, [_link(READ)]),
            _response(200, [_link(READ), _link(LIST)]),
        ]

        _run_main(module, blade)

        blade.post_object_store_roles_object_store_access_policies.assert_called_once()
        kwargs = blade.post_object_store_roles_object_store_access_policies.call_args[1]
        assert kwargs["member_names"] == [FULL]
        assert kwargs["policy_names"] == [LIST]
        blade.delete_object_store_roles_object_store_access_policies.assert_not_called()
        result = module.exit_json.call_args[1]
        assert result["changed"] is True
        assert result["role"]["access_policies"] == [READ, LIST]

    def test_attach_check_mode(self):
        module = _module(check_mode=True, access_policies=[LIST])
        blade = _blade(role=_role(), attached=[READ])

        _run_main(module, blade)

        blade.post_object_store_roles_object_store_access_policies.assert_not_called()
        result = module.exit_json.call_args[1]
        assert result["changed"] is True
        assert result["role"]["access_policies"] == [READ, LIST]

    def test_attach_api_error_fails(self):
        module = _module(access_policies=[LIST])
        blade = _blade(role=_role(), attached=[])
        blade.post_object_store_roles_object_store_access_policies.return_value = (
            _response(400)
        )

        _run_main(module, blade)

        assert (
            "Failed to attach access policy " + LIST
            in module.fail_json.call_args[1]["msg"]
        )

    def test_remove_access_policies_detaches(self):
        module = _module(remove_access_policies=[READ])
        blade = _blade(role=_role(), attached=[READ, LIST])
        blade.get_object_store_roles_object_store_access_policies.side_effect = [
            _response(200, [_link(READ), _link(LIST)]),
            _response(200, [_link(LIST)]),
        ]

        _run_main(module, blade)

        blade.delete_object_store_roles_object_store_access_policies.assert_called_once()
        kwargs = blade.delete_object_store_roles_object_store_access_policies.call_args[
            1
        ]
        assert kwargs["member_names"] == [FULL]
        assert kwargs["policy_names"] == [READ]
        result = module.exit_json.call_args[1]
        assert result["changed"] is True
        assert result["role"]["access_policies"] == [LIST]

    def test_remove_access_policies_idempotent(self):
        module = _module(remove_access_policies=[READ])
        blade = _blade(role=_role(), attached=[LIST])

        _run_main(module, blade)

        # the unattached name is validated, then nothing is written
        blade.get_object_store_access_policies.assert_called_once()
        assert blade.get_object_store_access_policies.call_args[1]["names"] == [READ]
        blade.delete_object_store_roles_object_store_access_policies.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False
        module.warn.assert_not_called()

    def test_remove_attached_policy_skips_existence_lookup(self):
        module = _module(remove_access_policies=[READ])
        blade = _blade(role=_role(), attached=[READ])
        blade.get_object_store_roles_object_store_access_policies.side_effect = [
            _response(200, [_link(READ)]),
            _response(200, []),
        ]

        _run_main(module, blade)

        blade.get_object_store_access_policies.assert_not_called()
        blade.delete_object_store_roles_object_store_access_policies.assert_called_once()
        result = module.exit_json.call_args[1]
        assert result["changed"] is True
        assert result["role"]["access_policies"] == []

    def test_remove_unknown_policy_detaches_nothing(self):
        """A policy that does not exist is not attached: the rest of the
        task is carried out and nothing is detached"""
        module = _module(
            max_session_duration="2h", remove_access_policies=["pure:policy/no-such"]
        )
        blade = _blade(role=_role(3600000), attached=[READ], policies_valid=False)

        _run_main(module, blade)

        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        blade.patch_object_store_roles.assert_called_once()
        blade.post_object_store_roles_object_store_access_policies.assert_not_called()
        blade.delete_object_store_roles_object_store_access_policies.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_remove_unknown_bare_policy_reports_no_change(self, check_mode):
        module = _module(check_mode=check_mode, remove_access_policies=["no-such"])
        blade = _blade(role=_role(), attached=[READ], policies_valid=False)

        _run_main(module, blade)

        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        blade.get_object_store_access_policies.assert_called_once_with(
            names=["acme/no-such"]
        )
        _assert_nothing_written(blade)
        result = module.exit_json.call_args[1]
        assert result["changed"] is False
        assert result["role"]["access_policies"] == [READ]

    def test_remove_policy_whose_lookup_is_refused_still_fails(self):
        """Only 'does not exist' means that a policy is not there"""
        module = _module(remove_access_policies=["no-such"])
        blade = _blade(role=_role(), attached=[READ], policies_valid=False)

        _run_main(module, blade, error="Operation not permitted.")

        assert module.fail_json.call_args[1]["msg"] == (
            "Failed to look up access policy acme/no-such. "
            "Error: Operation not permitted."
        )
        _assert_nothing_written(blade)

    def test_remove_known_unattached_with_exclusive_detaches_only_extras(self):
        module = _module(
            access_policies=[READ], remove_access_policies=["acme/x"], exclusive=True
        )
        blade = _blade(role=_role(), attached=[READ, LIST])
        blade.get_object_store_roles_object_store_access_policies.side_effect = [
            _response(200, [_link(READ), _link(LIST)]),
            _response(200, [_link(READ)]),
        ]

        _run_main(module, blade)

        blade.get_object_store_access_policies.assert_called_once()
        assert blade.get_object_store_access_policies.call_args[1]["names"] == [
            "acme/x"
        ]
        calls = (
            blade.delete_object_store_roles_object_store_access_policies.call_args_list
        )
        assert [c[1]["policy_names"] for c in calls] == [[LIST]]
        assert module.exit_json.call_args[1]["role"]["access_policies"] == [READ]

    def test_exclusive_detaches_extras(self):
        module = _module(access_policies=[LIST], exclusive=True)
        blade = _blade(role=_role(), attached=[READ, LIST])
        blade.get_object_store_roles_object_store_access_policies.side_effect = [
            _response(200, [_link(READ), _link(LIST)]),
            _response(200, [_link(LIST)]),
        ]

        _run_main(module, blade)

        blade.post_object_store_roles_object_store_access_policies.assert_not_called()
        kwargs = blade.delete_object_store_roles_object_store_access_policies.call_args[
            1
        ]
        assert kwargs["policy_names"] == [READ]
        result = module.exit_json.call_args[1]
        assert result["changed"] is True
        assert result["role"]["access_policies"] == [LIST]

    def test_detach_api_error_fails(self):
        module = _module(remove_access_policies=[READ])
        blade = _blade(role=_role(), attached=[READ])
        blade.delete_object_store_roles_object_store_access_policies.return_value = (
            _response(400)
        )

        _run_main(module, blade)

        assert (
            "Failed to detach access policy " + READ
            in module.fail_json.call_args[1]["msg"]
        )

    def test_exclusive_without_access_policies_detaches_all(self):
        module = _module(exclusive=True)
        blade = _blade(role=_role(), attached=[READ, LIST])
        blade.get_object_store_roles_object_store_access_policies.side_effect = [
            _response(200, [_link(READ), _link(LIST)]),
            _response(200, []),
        ]

        _run_main(module, blade)

        blade.post_object_store_roles_object_store_access_policies.assert_not_called()
        calls = (
            blade.delete_object_store_roles_object_store_access_policies.call_args_list
        )
        assert [c[1]["policy_names"] for c in calls] == [[READ], [LIST]]
        assert all(c[1]["member_names"] == [FULL] for c in calls)
        result = module.exit_json.call_args[1]
        assert result["changed"] is True
        assert result["role"]["access_policies"] == []

    def test_list_attached_policies_error_fails(self):
        module = _module(max_session_duration="2h", access_policies=[LIST])
        blade = _blade(role=_role(), attached=[READ])
        blade.get_object_store_roles_object_store_access_policies.return_value = (
            _response(400)
        )

        _run_main(module, blade, error="Internal error")

        assert (
            "Failed to list access policies for role " + FULL
            in module.fail_json.call_args[1]["msg"]
        )
        blade.patch_object_store_roles.assert_not_called()
        blade.post_object_store_roles_object_store_access_policies.assert_not_called()
        blade.delete_object_store_roles_object_store_access_policies.assert_not_called()

    def test_present_account_missing_fails(self):
        module = _module()
        blade = _blade(role=None, account=False)

        _run_main(module, blade)

        blade.get_object_store_roles.assert_not_called()
        blade.post_object_store_roles.assert_not_called()
        assert (
            "Object store account acme does not exist"
            in module.fail_json.call_args[1]["msg"]
        )

    def test_present_account_lookup_error_fails(self):
        module = _module()
        blade = _blade(role=None, account=False)

        _run_main(module, blade, error="Permission denied")

        blade.get_object_store_roles.assert_not_called()
        blade.post_object_store_roles.assert_not_called()
        assert (
            "Failed to look up object store account acme. Error: Permission denied"
            in module.fail_json.call_args[1]["msg"]
        )

    # ---------------- absent ----------------

    def test_absent_deletes_role(self):
        module = _module(state="absent")
        blade = _blade(role=_role())

        _run_main(module, blade)

        blade.delete_object_store_roles.assert_called_once_with(names=[FULL])
        assert module.exit_json.call_args[1]["changed"] is True

    def test_absent_idempotent_when_role_missing(self):
        module = _module(state="absent")
        blade = _blade(role=None)

        _run_main(module, blade)

        blade.delete_object_store_roles.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    def test_absent_idempotent_when_account_missing(self):
        module = _module(state="absent")
        blade = _blade(role=None, account=False)

        _run_main(module, blade)

        blade.get_object_store_roles.assert_not_called()
        blade.delete_object_store_roles.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    def test_absent_role_lookup_error_fails(self):
        module = _module(state="absent")
        blade = _blade(role=None)

        _run_main(module, blade, error="Internal error")

        blade.delete_object_store_roles.assert_not_called()
        assert (
            "Failed to look up object store role " + FULL + ". Error: Internal error"
            in module.fail_json.call_args[1]["msg"]
        )

    def test_absent_check_mode_skips_delete(self):
        module = _module(check_mode=True, state="absent")
        blade = _blade(role=_role())

        _run_main(module, blade)

        blade.delete_object_store_roles.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_absent_api_error_fails(self):
        module = _module(state="absent")
        blade = _blade(role=_role())
        blade.delete_object_store_roles.return_value = _response(400)

        _run_main(module, blade)

        assert (
            "Failed to delete object store role " + FULL
            in module.fail_json.call_args[1]["msg"]
        )

    # ---------------- gates ----------------

    def test_version_gate_fails_before_any_call(self):
        module = _module()
        blade = _blade(role=None)

        _run_main(module, blade, gate_fails=True)

        module.fail_json.assert_called_once()
        assert "REST version not supported" in module.fail_json.call_args[1]["msg"]
        blade.get_object_store_accounts.assert_not_called()
        blade.post_object_store_roles.assert_not_called()

    def test_bad_duration_fails_before_any_write(self):
        module = _module(max_session_duration="13h")
        blade = _blade(role=None)

        _run_main(module, blade)

        assert "between 1h and 12h" in module.fail_json.call_args[1]["msg"]
        blade.post_object_store_roles.assert_not_called()

    def test_fails_without_sdk(self):
        module = _module()
        blade = _blade(role=None)

        _run_main(module, blade, has_sdk=False)

        module.fail_json.assert_called_once()
        assert "py-pure-client" in module.fail_json.call_args[1]["msg"]

    def test_fleet_member_defaults_context_to_local_array(self):
        module = _module()
        blade = _blade(role=_role())
        blade.get_fleets.return_value = _response(200, [Mock()])
        local = Mock()
        local.name = "fb-local"
        blade.get_arrays.return_value = _response(200, [local])

        _run_main(module, blade)

        assert module.params["context"] == "fb-local"
        kwargs = blade.get_object_store_roles.call_args[1]
        assert kwargs["context_names"] == ["fb-local"]


def _assert_nothing_written(blade):
    blade.post_object_store_roles.assert_not_called()
    blade.patch_object_store_roles.assert_not_called()
    blade.delete_object_store_roles.assert_not_called()
    blade.post_object_store_roles_object_store_access_policies.assert_not_called()
    blade.delete_object_store_roles_object_store_access_policies.assert_not_called()


class TestRealmChecks:
    """Accounts in a realm, a qualifier on the role name, policies of another account"""

    # ---------------- qualifier on the role name ----------------

    @pytest.mark.parametrize(
        "account, name",
        [
            (ACCOUNT, "realm1::analytics"),
            (RACCOUNT, "realm1::analytics"),
            (ACCOUNT, "acme/analytics"),
            (RACCOUNT, "realm1::acme/analytics"),
        ],
    )
    @pytest.mark.parametrize("check_mode", [True, False])
    def test_qualified_role_name_fails_before_any_call(self, check_mode, account, name):
        module = _module(
            check_mode=check_mode, state="present", account=account, name=name
        )
        blade = _blade(role=None)

        _run_main(module, blade)

        module.exit_json.assert_not_called()
        module.warn.assert_not_called()
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "Invalid role name " in msg and name in msg
        assert "realm::account" in msg
        assert blade.mock_calls == []

    @pytest.mark.parametrize(
        "account, name",
        [
            (ACCOUNT, "realm1::analytics"),
            (RACCOUNT, "realm1::analytics"),
            (ACCOUNT, "acme/analytics"),
            (RACCOUNT, "realm1::acme/analytics"),
            (ACCOUNT, "analytics/"),
            (ACCOUNT, "/analytics"),
        ],
    )
    @pytest.mark.parametrize("check_mode", [True, False])
    def test_qualified_role_name_is_no_role_to_delete(self, check_mode, account, name):
        """No role has such a name, so state=absent has nothing to delete:
        no change, one warning, and the array is not asked"""
        module = _module(
            check_mode=check_mode, state="absent", account=account, name=name
        )
        blade = _blade(role=_role())

        _run_main(module, blade)

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once_with(
            "name {0!r} is not the name of one role: a role name cannot "
            "contain '::' or '/'. Nothing was removed.".format(name)
        )
        assert blade.mock_calls == []

    # ---------------- policy of another account ----------------

    @pytest.mark.parametrize(
        "account, policy, owner",
        [
            (RACCOUNT, "acme/reports", "acme"),
            (RACCOUNT, "realm1::other/reports", "realm1::other"),
            (RACCOUNT, "realm2::acme/reports", "realm2::acme"),
            (ACCOUNT, "realm1::acme/reports", "realm1::acme"),
            (ACCOUNT, "other/reports", "other"),
        ],
    )
    @pytest.mark.parametrize("check_mode", [True, False])
    def test_attach_policy_of_another_account_fails_before_any_write(
        self, check_mode, account, policy, owner
    ):
        module = _module(
            check_mode=check_mode,
            account=account,
            max_session_duration="2h",
            access_policies=[READ, policy],
        )
        blade = _blade(role=_role(account=account), attached=[])

        _run_main(module, blade)

        module.exit_json.assert_not_called()
        msg = module.fail_json.call_args[1]["msg"]
        assert (
            "Access policy {0} belongs to object store account {1}, not to {2}.".format(
                policy, owner, account
            )
            in msg
        )
        assert "(" + account + "/policy)" in msg
        _assert_nothing_written(blade)

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_create_with_policy_of_another_account_fails_before_post(self, check_mode):
        module = _module(
            check_mode=check_mode, account=RACCOUNT, access_policies=["acme/reports"]
        )
        blade = _blade(role=None)

        _run_main(module, blade)

        module.exit_json.assert_not_called()
        assert (
            "belongs to object store account acme, not to realm1::acme"
            in module.fail_json.call_args[1]["msg"]
        )
        _assert_nothing_written(blade)

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_create_with_remove_policy_of_another_account_creates_the_role(
        self, check_mode
    ):
        """A policy of another account cannot be attached to the role, so
        there is nothing to detach and the role is created"""
        module = _module(
            check_mode=check_mode,
            account=RACCOUNT,
            remove_access_policies=["acme/reports"],
        )
        blade = _blade(role=None)
        blade.get_object_store_roles.side_effect = [
            _response(400),
            _response(200, [_role(account=RACCOUNT)]),
        ]

        _run_main(module, blade)

        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        assert blade.post_object_store_roles.call_count == (0 if check_mode else 1)
        blade.delete_object_store_roles_object_store_access_policies.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_remove_policy_of_another_account_detaches_nothing(self, check_mode):
        """acme/reports is not realm1::acme/reports: the attached policy of
        the role's own account stays"""
        module = _module(
            check_mode=check_mode,
            account=RACCOUNT,
            remove_access_policies=["acme/reports"],
        )
        blade = _blade(
            role=_role(account=RACCOUNT), attached=[RACCOUNT + "/reports", READ]
        )

        _run_main(module, blade)

        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        _assert_nothing_written(blade)
        result = module.exit_json.call_args[1]
        assert result["changed"] is False
        assert result["role"]["access_policies"] == [RACCOUNT + "/reports", READ]

    def test_missing_policy_named_without_the_realm_prefix_gets_a_hint(self):
        module = _module(
            check_mode=True, account=RACCOUNT, access_policies=["Acme/reports"]
        )
        blade = _blade(role=_role(account=RACCOUNT), policies_valid=False)

        _run_main(module, blade)

        assert module.fail_json.call_args[1]["msg"] == (
            "Access policy Acme/reports does not exist. Policies of the "
            "account realm1::acme are named realm1::acme/policy."
        )
        _assert_nothing_written(blade)

    @pytest.mark.parametrize(
        "account, policy, looked_up",
        [
            (RACCOUNT, "pure:policy/no-such", "pure:policy/no-such"),
            (RACCOUNT, "no-such", "realm1::acme/no-such"),
            (RACCOUNT, "other/no-such", "other/no-such"),
            (ACCOUNT, "other/no-such", "other/no-such"),
        ],
    )
    def test_missing_policy_message_has_no_hint_otherwise(
        self, account, policy, looked_up
    ):
        module = _module(account=account, access_policies=[policy])
        blade = _blade(role=_role(account=account), policies_valid=False)

        _run_main(module, blade)

        assert module.fail_json.call_args[1]["msg"] == (
            "Access policy {0} does not exist.".format(looked_up)
        )
        _assert_nothing_written(blade)

    # ---------------- what the array accepts stays accepted ----------------

    def test_realm_account_create_uses_qualified_names(self):
        module = _module(
            account=RACCOUNT,
            max_session_duration="2h",
            access_policies=["reports", RACCOUNT + "/audit", READ],
        )
        blade = _blade(role=None)
        blade.get_object_store_roles.side_effect = [
            _response(400),
            _response(200, [_role(7200000, RACCOUNT)]),
        ]

        _run_main(module, blade)

        wanted = [[RACCOUNT + "/reports"], [RACCOUNT + "/audit"], [READ]]
        assert blade.get_object_store_accounts.call_args[1]["names"] == [RACCOUNT]
        assert blade.post_object_store_roles.call_args[1]["names"] == [RFULL]
        lookups = blade.get_object_store_access_policies.call_args_list
        assert [c[1]["names"] for c in lookups] == wanted
        links = (
            blade.post_object_store_roles_object_store_access_policies.call_args_list
        )
        assert [c[1]["policy_names"] for c in links] == wanted
        assert all(c[1]["member_names"] == [RFULL] for c in links)
        result = module.exit_json.call_args[1]
        assert result["changed"] is True
        assert result["role"]["name"] == RFULL
        assert result["role"]["account"] == RACCOUNT

    def test_realm_account_update_and_detach_use_qualified_names(self):
        module = _module(
            account=RACCOUNT,
            max_session_duration="2h",
            remove_access_policies=["reports"],
        )
        blade = _blade(role=_role(account=RACCOUNT), attached=[RACCOUNT + "/reports"])

        _run_main(module, blade)

        assert blade.patch_object_store_roles.call_args[1]["names"] == [RFULL]
        kwargs = blade.delete_object_store_roles_object_store_access_policies.call_args[
            1
        ]
        assert kwargs["member_names"] == [RFULL]
        assert kwargs["policy_names"] == [RACCOUNT + "/reports"]
        assert module.exit_json.call_args[1]["changed"] is True

    def test_realm_account_absent_deletes_qualified_name(self):
        module = _module(account=RACCOUNT, state="absent")
        blade = _blade(role=_role(account=RACCOUNT))

        _run_main(module, blade)

        assert blade.delete_object_store_roles.call_args[1]["names"] == [RFULL]
        assert module.exit_json.call_args[1]["changed"] is True

    def test_realm_account_create_check_mode_reports_qualified_names(self):
        module = _module(
            check_mode=True, account=RACCOUNT, access_policies=["reports", READ]
        )
        blade = _blade(role=None)

        _run_main(module, blade)

        _assert_nothing_written(blade)
        result = module.exit_json.call_args[1]
        assert result["changed"] is True
        assert result["role"]["name"] == RFULL
        assert result["role"]["account"] == RACCOUNT
        assert result["role"]["access_policies"] == [RACCOUNT + "/reports", READ]

    def test_role_name_with_the_characters_the_array_allows_is_not_refused(self):
        name = "a+b=c,d.e@f_g-h"
        module = _module(account=RACCOUNT, name=name)
        blade = _blade(role=None)

        _run_main(module, blade)

        assert blade.post_object_store_roles.call_args[1]["names"] == [
            RACCOUNT + "/" + name
        ]
        assert module.exit_json.call_args[1]["changed"] is True

    def test_account_and_policy_in_another_spelling_are_accepted(self):
        """The array resolves names without regard to case and answers with
        its own spelling: the references still name the same account."""
        module = _module(
            account="Realm1::Acme", access_policies=["REALM1::ACME/reports"]
        )
        blade = _blade(role=_role(account=RACCOUNT))

        _run_main(module, blade)

        blade.post_object_store_roles_object_store_access_policies.assert_called_once()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_owner_id_decides_when_the_names_are_spelled_differently(self):
        """Defensive, not an observed array shape: the same account ID is the
        same account, however the two references spell its name."""
        module = _module(account=RACCOUNT, access_policies=[RACCOUNT + "/reports"])
        blade = _blade(role=_role(account=RACCOUNT))
        policy = _policy(RACCOUNT + "/reports")
        policy.account.name = "acme"
        blade.get_object_store_access_policies.side_effect = None
        blade.get_object_store_access_policies.return_value = _response(200, [policy])

        _run_main(module, blade)

        blade.post_object_store_roles_object_store_access_policies.assert_called_once()
        assert module.exit_json.call_args[1]["changed"] is True

    # References without an ID were not seen on the array. The names are
    # the fallback and are compared without regard to case.

    @pytest.mark.parametrize(
        "account, policy",
        [
            (RACCOUNT, RACCOUNT + "/reports"),
            ("Realm1::Acme", "REALM1::ACME/reports"),
            (ACCOUNT, ACCOUNT + "/reports"),
        ],
    )
    def test_without_ids_own_policy_is_accepted_by_name(self, account, policy):
        module = _module(account=account, access_policies=[policy])
        blade = _blade(role=_role(account=account.lower()), ids=False)

        _run_main(module, blade)

        blade.post_object_store_roles_object_store_access_policies.assert_called_once()
        assert module.exit_json.call_args[1]["changed"] is True

    @pytest.mark.parametrize(
        "account, policy, owner",
        [
            (RACCOUNT, "acme/reports", "acme"),
            (ACCOUNT, "realm1::acme/reports", "realm1::acme"),
        ],
    )
    @pytest.mark.parametrize("check_mode", [True, False])
    def test_without_ids_policy_of_another_account_fails_by_name(
        self, check_mode, account, policy, owner
    ):
        module = _module(
            check_mode=check_mode, account=account, access_policies=[policy]
        )
        blade = _blade(role=_role(account=account), ids=False)

        _run_main(module, blade)

        module.exit_json.assert_not_called()
        assert (
            "belongs to object store account {0}, not to {1}.".format(owner, account)
            in module.fail_json.call_args[1]["msg"]
        )
        _assert_nothing_written(blade)

    @pytest.mark.parametrize("reference", ["empty", "missing"])
    def test_policy_without_an_owning_account_is_accepted(self, reference):
        module = _module(account=RACCOUNT, access_policies=["shared/reports"])
        blade = _blade(role=_role(account=RACCOUNT), owners={"shared/reports": None})
        if reference == "missing":
            policy = Mock()
            policy.name = "shared/reports"
            policy.account = None
            blade.get_object_store_access_policies.side_effect = None
            blade.get_object_store_access_policies.return_value = _response(
                200, [policy]
            )

        _run_main(module, blade)

        blade.post_object_store_roles_object_store_access_policies.assert_called_once()
        assert module.exit_json.call_args[1]["changed"] is True

    # ---------------- added in review ----------------

    @pytest.mark.parametrize("state", ["present", "absent"])
    @pytest.mark.parametrize("check_mode", [True, False])
    def test_qualified_role_name_is_settled_before_the_login(self, check_mode, state):
        """get_system() logs in, which is the first request to the array: the
        role name is refused before it, and with state=absent reported as
        no role to delete before it."""
        module = _module(check_mode=check_mode, state=state, name="realm1::analytics")
        with ExitStack() as stack:
            stack.enter_context(patch(MODULE + ".AnsibleModule", return_value=module))
            login = stack.enter_context(patch(MODULE + ".get_system"))
            version = stack.enter_context(patch(MODULE + ".get_rest_api_version"))
            stack.enter_context(patch(MODULE + ".HAS_PYPURECLIENT", True))
            with pytest.raises(SystemExit):
                main()

        login.assert_not_called()
        version.assert_not_called()
        if state == "absent":
            module.fail_json.assert_not_called()
            module.exit_json.assert_called_once_with(changed=False)
            module.warn.assert_called_once()
        else:
            module.exit_json.assert_not_called()
            assert "Invalid role name " in module.fail_json.call_args[1]["msg"]

    @pytest.mark.parametrize("given", [RACCOUNT, "REALM1::ACME"])
    def test_without_ids_the_spelling_of_the_array_is_compared_without_case(
        self, given
    ):
        """No IDs, and the array spells the account with capitals in both
        references: it is still the role's own account."""
        module = _module(account=given, access_policies=[given + "/reports"])
        blade = _blade(role=_role(account=RACCOUNT), ids=False)
        account = _account(given, ids=False)
        account.name = "Realm1::Acme"
        blade.get_object_store_accounts.side_effect = None
        blade.get_object_store_accounts.return_value = _response(200, [account])
        policy = _policy(given + "/reports", ids=False)
        policy.account.name = "Realm1::Acme"
        blade.get_object_store_access_policies.side_effect = None
        blade.get_object_store_access_policies.return_value = _response(200, [policy])

        _run_main(module, blade)

        module.fail_json.assert_not_called()
        blade.post_object_store_roles_object_store_access_policies.assert_called_once()
        assert module.exit_json.call_args[1]["changed"] is True


class TestSpelling:
    """A policy or an account given in another case than the array stores it.

    The array resolves a name without regard to case and answers with its
    own spelling. Asked to attach an attached policy again it refuses with
    "Policy has already been added to the role."
    """

    OWN = RACCOUNT + "/reports"

    @pytest.mark.parametrize(
        "account, policy, attached",
        [
            (RACCOUNT, "REALM1::ACME/REPORTS", OWN),
            ("REALM1::ACME", "reports", OWN),
            (RACCOUNT, "Reports", OWN),
            (RACCOUNT, "PURE:POLICY/OBJECT-READ", READ),
        ],
    )
    @pytest.mark.parametrize("check_mode", [True, False])
    def test_attached_policy_in_another_spelling_is_not_attached_again(
        self, check_mode, account, policy, attached
    ):
        module = _module(
            check_mode=check_mode, account=account, access_policies=[policy]
        )
        blade = _blade(
            role=_role(account=RACCOUNT), attached=[attached], stored=[attached]
        )

        _run_main(module, blade)

        module.fail_json.assert_not_called()
        _assert_nothing_written(blade)
        result = module.exit_json.call_args[1]
        assert result["changed"] is False
        assert result["role"]["access_policies"] == [attached]

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_removal_in_another_spelling_detaches_the_attached_policy(self, check_mode):
        module = _module(
            check_mode=check_mode,
            account=RACCOUNT,
            remove_access_policies=["REALM1::ACME/REPORTS"],
        )
        blade = _blade(
            role=_role(account=RACCOUNT), attached=[self.OWN, READ], stored=[self.OWN]
        )
        blade.get_object_store_roles_object_store_access_policies.side_effect = [
            _response(200, [_link(self.OWN), _link(READ)]),
            _response(200, [_link(READ)]),
        ]

        _run_main(module, blade)

        detach = blade.delete_object_store_roles_object_store_access_policies
        if check_mode:
            detach.assert_not_called()
        else:
            detach.assert_called_once()
            assert detach.call_args[1]["policy_names"] == [self.OWN]
        blade.post_object_store_roles_object_store_access_policies.assert_not_called()
        result = module.exit_json.call_args[1]
        assert result["changed"] is True
        assert result["role"]["access_policies"] == [READ]

    def test_exclusive_keeps_the_wanted_policy_in_another_spelling(self):
        module = _module(
            account=RACCOUNT, access_policies=["REALM1::ACME/REPORTS"], exclusive=True
        )
        blade = _blade(
            role=_role(account=RACCOUNT), attached=[self.OWN, READ], stored=[self.OWN]
        )
        blade.get_object_store_roles_object_store_access_policies.side_effect = [
            _response(200, [_link(self.OWN), _link(READ)]),
            _response(200, [_link(self.OWN)]),
        ]

        _run_main(module, blade)

        blade.post_object_store_roles_object_store_access_policies.assert_not_called()
        calls = (
            blade.delete_object_store_roles_object_store_access_policies.call_args_list
        )
        assert [c[1]["policy_names"] for c in calls] == [[READ]]
        result = module.exit_json.call_args[1]
        assert result["changed"] is True
        assert result["role"]["access_policies"] == [self.OWN]

    def test_new_policy_is_attached_under_the_name_of_the_array(self):
        module = _module(account=RACCOUNT, access_policies=["REPORTS"])
        blade = _blade(role=_role(account=RACCOUNT), attached=[READ], stored=[self.OWN])

        _run_main(module, blade)

        attach = blade.post_object_store_roles_object_store_access_policies
        attach.assert_called_once()
        assert attach.call_args[1]["policy_names"] == [self.OWN]
        assert module.exit_json.call_args[1]["changed"] is True

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_create_attaches_under_the_names_of_the_array(self, check_mode):
        module = _module(
            check_mode=check_mode,
            account="REALM1::ACME",
            access_policies=["Reports", "PURE:POLICY/OBJECT-READ", "reports"],
        )
        blade = _blade(role=None, stored=[self.OWN, READ])
        blade.get_object_store_roles.side_effect = [
            _response(400),
            _response(200, [_role(account=RACCOUNT)]),
        ]

        _run_main(module, blade)

        module.fail_json.assert_not_called()
        attach = blade.post_object_store_roles_object_store_access_policies
        if check_mode:
            _assert_nothing_written(blade)
            result = module.exit_json.call_args[1]
            assert result["role"]["name"] == RFULL
            assert result["role"]["account"] == RACCOUNT
            assert result["role"]["access_policies"] == [self.OWN, READ]
        else:
            # the role is created and addressed under the account's stored name
            assert blade.post_object_store_roles.call_args[1]["names"] == [RFULL]
            assert [c[1]["member_names"] for c in attach.call_args_list] == [
                [RFULL],
                [RFULL],
            ]
            assert [c[1]["policy_names"] for c in attach.call_args_list] == [
                [self.OWN],
                [READ],
            ]
        assert module.exit_json.call_args[1]["changed"] is True

    def test_existing_role_is_addressed_under_its_stored_name(self):
        """The array attaches a policy only to a role named as it stores it."""
        module = _module(
            account="REALM1::ACME",
            name="ANALYTICS",
            max_session_duration="2h",
            access_policies=[LIST],
            remove_access_policies=[READ],
        )
        blade = _blade(role=_role(account=RACCOUNT), attached=[READ])

        _run_main(module, blade)

        module.fail_json.assert_not_called()
        assert blade.patch_object_store_roles.call_args[1]["names"] == [RFULL]
        attach = blade.post_object_store_roles_object_store_access_policies
        assert attach.call_args[1]["member_names"] == [RFULL]
        detach = blade.delete_object_store_roles_object_store_access_policies
        assert detach.call_args[1]["member_names"] == [RFULL]
        listing = blade.get_object_store_roles_object_store_access_policies
        assert listing.call_args[1]["member_names"] == [RFULL]
        assert module.exit_json.call_args[1]["changed"] is True

    def test_absent_deletes_the_role_under_its_stored_name(self):
        module = _module(account="REALM1::ACME", name="ANALYTICS", state="absent")
        blade = _blade(role=_role(account=RACCOUNT))

        _run_main(module, blade)

        assert blade.delete_object_store_roles.call_args[1]["names"] == [RFULL]
        assert module.exit_json.call_args[1]["changed"] is True

    def test_another_name_from_the_array_is_not_taken_over(self):
        """Only a difference in case is adopted from the array's answer."""
        module = _module(account=ACCOUNT, access_policies=[READ])
        blade = _blade(role=None)
        account = _account(ACCOUNT)
        account.name = "somebody-else"
        blade.get_object_store_accounts.side_effect = None
        blade.get_object_store_accounts.return_value = _response(200, [account])

        _run_main(module, blade)

        assert blade.post_object_store_roles.call_args[1]["names"] == [FULL]

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_clash_is_found_under_the_names_of_the_array(self, check_mode):
        module = _module(
            check_mode=check_mode,
            account=RACCOUNT,
            access_policies=[self.OWN],
            remove_access_policies=["REALM1::ACME/REPORTS"],
        )
        blade = _blade(
            role=_role(account=RACCOUNT), attached=[self.OWN], stored=[self.OWN]
        )

        _run_main(module, blade)

        module.exit_json.assert_not_called()
        assert "both access_policies" in module.fail_json.call_args[1]["msg"]
        _assert_nothing_written(blade)

    def test_requested_policies_uses_the_names_of_the_array(self):
        module = _module(access_policies=["Reports", "reports", READ])
        names = {"acme/Reports": "acme/reports"}
        assert _requested_policies(module, "access_policies", names) == [
            "acme/reports",
            READ,
        ]

    def test_desired_policy_changes_uses_the_names_of_the_array(self):
        module = _module(
            access_policies=["Reports"], remove_access_policies=[LIST.upper()]
        )
        names = {"acme/Reports": "acme/reports", LIST.upper(): LIST}
        to_attach, to_detach = _desired_policy_changes(
            module, ["acme/reports", LIST], names
        )
        assert to_attach == []
        assert to_detach == [LIST]

    @pytest.mark.parametrize("role", [None, "existing"])
    @pytest.mark.parametrize("check_mode", [True, False])
    def test_policy_lookup_error_is_not_reported_as_missing(self, check_mode, role):
        """Only the array's "does not exist" answer means a missing policy."""
        module = _module(
            check_mode=check_mode,
            account=RACCOUNT,
            max_session_duration="2h",
            access_policies=["acme/reports"],
        )
        blade = _blade(
            role=_role(account=RACCOUNT) if role else None, policies_valid=False
        )
        if not role:
            blade.get_object_store_roles.return_value = _response(200, [])

        _run_main(module, blade, error="Internal error")

        module.exit_json.assert_not_called()
        assert module.fail_json.call_args[1]["msg"] == (
            "Failed to look up access policy acme/reports. Error: Internal error"
        )
        _assert_nothing_written(blade)


def _answer(items=()):
    """A valid answer of the array: the items of the request."""
    return SimpleNamespace(status_code=200, items=list(items), errors=[])


def _refusal(message):
    """An error answer of the array: it has errors and no items."""
    return SimpleNamespace(status_code=400, errors=[SimpleNamespace(message=message)])


def _message(response, default="Unknown error"):
    """What module_utils.common.get_error_message returns."""
    errors = list(getattr(response, "errors", None) or [])
    return errors[0].message if errors else default


class _Array:
    """The object store accounts, roles and access policies of an array.

    A read is answered the way the array answers it: names match without
    regard to case and to blanks around them and come back as stored, a
    comma separates names, a name with a * is a pattern, a name the array
    does not hold is a 400 that says "does not exist" and a pattern without
    a match a 400 that says "was not found". A request that changes or
    removes something takes one name. A request for an array that is not in
    the fleet is refused.
    """

    ACCOUNTS = ("acme", "other", "realm1::acme")
    ROLES = ("acme/analytics", "acme/ingest", "other/analytics", RFULL)
    POLICIES = (
        READ,
        LIST,
        "acme/reports",
        "acme/billing",
        "other/reports",
        "realm1::acme/reports",
    )
    LINKS = (
        (FULL, READ),
        (FULL, "acme/reports"),
        (FULL, "acme/billing"),
        ("acme/ingest", READ),
        ("acme/ingest", "acme/reports"),
        ("other/analytics", READ),
        (RFULL, READ),
        (RFULL, "realm1::acme/reports"),
    )

    def __init__(self):
        self.accounts = {
            name: SimpleNamespace(id="account-" + name, name=name)
            for name in self.ACCOUNTS
        }
        self.roles = {}
        for name in self.ROLES:
            owner = self.accounts[name.rpartition("/")[0]]
            self.roles[name] = SimpleNamespace(
                name=name,
                account=SimpleNamespace(id=owner.id, name=owner.name),
                prn="prn::" + name,
                max_session_duration=3600000,
                trusted_entities=[],
            )
        self.policies = {}
        for name in self.POLICIES:
            account = SimpleNamespace()
            if not name.startswith("pure:policy/"):
                owner = self.accounts[name.rpartition("/")[0]]
                account = SimpleNamespace(id=owner.id, name=owner.name)
            self.policies[name] = SimpleNamespace(name=name, account=account)
        self.links = list(self.LINKS)
        self.fleet = []
        self.refuse = {}
        blade = Mock()
        blade.get_fleets.side_effect = lambda **kwargs: _answer(
            [SimpleNamespace(name="fleet1")] if self.fleet else []
        )
        blade.get_arrays.side_effect = lambda **kwargs: _answer(
            [SimpleNamespace(name=self.fleet[0])]
        )
        blade.get_object_store_accounts.side_effect = self._reader(
            "accounts", "Object store account"
        )
        blade.get_object_store_roles.side_effect = self._reader(
            "roles", "Object store role"
        )
        blade.get_object_store_access_policies.side_effect = self._reader(
            "policies", "Policy"
        )
        blade.get_object_store_roles_object_store_access_policies.side_effect = (
            self._get_links
        )
        blade.post_object_store_roles.side_effect = self._post_role
        blade.patch_object_store_roles.side_effect = self._patch_role
        blade.delete_object_store_roles.side_effect = self._delete_role
        blade.post_object_store_roles_object_store_access_policies.side_effect = (
            self._post_link
        )
        blade.delete_object_store_roles_object_store_access_policies.side_effect = (
            self._delete_link
        )
        self.blade = blade

    def writes(self):
        """The requests that change the array, in order."""
        return [
            (call[0], call[2])
            for call in self.blade.mock_calls
            if call[0].startswith(("post_", "patch_", "delete_"))
        ]

    def policies_of(self, role):
        return [policy for member, policy in self.links if member == role]

    def _refused(self, what, context_names):
        if context_names is not None and context_names[0] not in self.fleet:
            return _refusal(NOT_IN_FLEET)
        if what in self.refuse:
            return _refusal(self.refuse[what])
        return None

    @staticmethod
    def _named(store, names, what):
        """The stored names a read names, or the refusal of the array."""
        if not names[0].strip():
            return _refusal("Missing or invalid parameter.")
        found = []
        for name in names[0].split(","):
            name = name.strip().lower()
            if not name:
                continue
            if "*" in name:
                hits = [key for key in store if fnmatch.fnmatchcase(key.lower(), name)]
                if not hits:
                    return _refusal(what + " was not found.")
            else:
                hits = [key for key in store if key.lower() == name]
                if not hits:
                    return _refusal(what + " does not exist.")
            found += [key for key in hits if key not in found]
        return found or _refusal(what + " does not exist.")

    @staticmethod
    def _one(store, names, what):
        """The stored name a changing request names, or the refusal."""
        name = names[0].strip().lower()
        hits = [key for key in store if key.lower() == name]
        if "," in name or "*" in name or not hits:
            return _refusal(what + " does not exist.")
        return hits[0]

    def _reader(self, kind, what):
        def read(names=None, context_names=None):
            refused = self._refused(kind, context_names)
            if refused:
                return refused
            store = getattr(self, kind)
            found = self._named(store, names, what)
            if not isinstance(found, list):
                return found
            return _answer(store[key] for key in found)

        return read

    def _get_links(self, member_names=None, context_names=None):
        refused = self._refused("links", context_names)
        if refused:
            return refused
        found = self._named(self.roles, member_names, "Member")
        if not isinstance(found, list):
            return found
        return _answer(
            SimpleNamespace(
                member=SimpleNamespace(name=member),
                policy=SimpleNamespace(name=policy),
            )
            for member, policy in self.links
            if member in found
        )

    def _post_role(self, names=None, object_store_role=None, context_names=None):
        refused = self._refused("post", context_names)
        if refused:
            return refused
        if names[0].rpartition("/")[0] not in self.accounts:
            return _refusal("Object store account does not exist.")
        owner = self.accounts[names[0].rpartition("/")[0]]
        self.roles[names[0]] = SimpleNamespace(
            name=names[0],
            account=SimpleNamespace(id=owner.id, name=owner.name),
            prn="prn::" + names[0],
            max_session_duration=3600000,
            trusted_entities=[],
        )
        return _answer()

    def _patch_role(self, names=None, object_store_role=None, context_names=None):
        refused = self._refused("patch", context_names)
        return refused or _answer()

    def _delete_role(self, names=None, context_names=None):
        refused = self._refused("delete", context_names)
        if refused:
            return refused
        role = self._one(self.roles, names, "Object store role")
        if not isinstance(role, str):
            return role
        del self.roles[role]
        self.links = [link for link in self.links if link[0] != role]
        return _answer()

    def _post_link(self, member_names=None, policy_names=None, context_names=None):
        refused = self._refused("attach", context_names)
        if refused:
            return refused
        self.links.append((member_names[0], policy_names[0]))
        return _answer()

    def _delete_link(self, member_names=None, policy_names=None, context_names=None):
        refused = self._refused("detach", context_names)
        if refused:
            return refused
        role = self._one(self.roles, member_names, "Member")
        policy = self._one(self.policies, policy_names, "Policy")
        if not isinstance(role, str) or not isinstance(policy, str):
            return role if not isinstance(role, str) else policy
        if (role, policy) not in self.links:
            return _refusal("Policy is not attached to the member.")
        self.links.remove((role, policy))
        return _answer()


def _task(array, check_mode=False, too_old=False, **params):
    """Run main() for a task against the array and return the module mock.

    too_old stands for an array below the REST version of roles. The calls
    of get_system() are kept as module.login.
    """
    module = _module(check_mode=check_mode, **params)
    with ExitStack() as stack:
        stack.enter_context(patch(MODULE + ".AnsibleModule", return_value=module))
        login = stack.enter_context(
            patch(MODULE + ".get_system", return_value=array.blade)
        )
        stack.enter_context(patch(MODULE + ".get_error_message", side_effect=_message))
        loose = stack.enter_context(patch(MODULE + ".LooseVersion"))
        stack.enter_context(
            patch(MODULE + ".ObjectStoreRole", side_effect=lambda **kwargs: kwargs)
        )
        stack.enter_context(
            patch(MODULE + ".ObjectStoreRolePost", side_effect=lambda **kwargs: kwargs)
        )
        stack.enter_context(patch(MODULE + ".HAS_PYPURECLIENT", True))
        loose.return_value.__gt__ = Mock(return_value=too_old)
        with pytest.raises(SystemExit):
            main()
    module.login = login
    return module


def _no_name_warning(label, shown, reason):
    return "{0} {1!r} is not the name of one object: {2}. Nothing was removed.".format(
        label, shown, reason
    )


def _left_out_warning(*groups):
    """The warning for entries of remove_access_policies that name no policy;
    groups are (reason, entry, ...)."""
    return (
        "remove_access_policies entries left out, none is the name of one "
        "object: {0}. Nothing was removed for them.".format(
            "; ".join(
                "{0} ({1})".format(", ".join(repr(e) for e in group[1:]), group[0])
                for group in groups
            )
        )
    )


# account and name of a role that cannot exist, with the part the warning
# shows and the reason it gives
NO_ROLE_NAMES = [
    (ACCOUNT, "analytics,ingest", "name", "analytics,ingest", LIST_OR_PATTERN),
    (ACCOUNT, "analytics,", "name", "analytics,", LIST_OR_PATTERN),
    (ACCOUNT, ",analytics", "name", ",analytics", LIST_OR_PATTERN),
    (ACCOUNT, "analytics*", "name", "analytics*", LIST_OR_PATTERN),
    (ACCOUNT, "an*", "name", "an*", LIST_OR_PATTERN),
    (ACCOUNT, "*", "name", "*", LIST_OR_PATTERN),
    (ACCOUNT, "", "name", "", EMPTY),
    (ACCOUNT, "  ", "name", "  ", EMPTY),
    (ACCOUNT, "analytics\ningest", "name", "analytics\ningest", CONTROL_CHARACTER),
    (ACCOUNT, "acme/an*", "name", "acme/an*", LIST_OR_PATTERN),
    ("acme,other", ROLE, "account", "acme,other", LIST_OR_PATTERN),
    ("acme,", ROLE, "account", "acme,", LIST_OR_PATTERN),
    (",acme", ROLE, "account", ",acme", LIST_OR_PATTERN),
    ("ac*", ROLE, "account", "ac*", LIST_OR_PATTERN),
    ("*", ROLE, "account", "*", LIST_OR_PATTERN),
    ("", ROLE, "account", "", EMPTY),
    ("  ", ROLE, "account", "  ", EMPTY),
    ("realm1::ac*", ROLE, "account", "ac*", LIST_OR_PATTERN),
    ("realm1::acme,", ROLE, "account", "acme,", LIST_OR_PATTERN),
    ("realm*::acme", ROLE, "realm in account", "realm*", LIST_OR_PATTERN),
    ("realm1::", ROLE, "account", "", EMPTY),
    ("::acme", ROLE, "realm in account", "", EMPTY),
]


class TestRemovingTasks:
    """A task that removes reports no change for what is not there, or
    cannot be there, and removes nothing it does not name exactly"""

    def test_module_runs_with_the_name_helpers_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        for helper in ("absent_unless_one_object_name", "one_object_name"):
            assert getattr(sys.modules[MODULE], helper) is getattr(real_common, helper)

    # ---------------- state=absent: names ----------------

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("account,name,label,shown,reason", NO_ROLE_NAMES)
    def test_name_of_no_role_ends_the_removal_unchanged(
        self, check_mode, account, name, label, shown, reason
    ):
        """Decided from the task alone: nothing is read and nothing is
        deleted, although the array would answer a list or a pattern with
        accounts and roles"""
        array = _Array()

        module = _task(
            array,
            check_mode=check_mode,
            state="absent",
            account=account,
            name=name,
            max_session_duration="5 fortnights",
            context="array9",
        )

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once_with(_no_name_warning(label, shown, reason))
        module.login.assert_not_called()
        assert array.blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "account,name",
        [
            (ACCOUNT, "an*"),
            (ACCOUNT, "*"),
            (ACCOUNT, "analytics,"),
            ("ac*", ROLE),
            ("acme,", ROLE),
            ("", ROLE),
        ],
    )
    def test_only_a_removing_task_is_settled_by_its_name(
        self, check_mode, account, name
    ):
        """state=present is not ended with a warning: a pattern is refused
        before the array is contacted, any other name goes to the array as
        given"""
        array = _Array()

        module = _task(
            array, check_mode=check_mode, state="present", account=account, name=name
        )

        module.warn.assert_not_called()
        if "*" in account + name:
            module.exit_json.assert_not_called()
            assert "the array reads * as a pattern." in (
                module.fail_json.call_args[1]["msg"]
            )
            assert array.blade.mock_calls == []
        else:
            array.blade.get_object_store_accounts.assert_called_once_with(
                names=[account]
            )

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "account,name",
        [
            (ACCOUNT, "gone"),
            ("gone", ROLE),
            ("realm1::gone", ROLE),
            ("realm9::acme", ROLE),
            (RACCOUNT, "ingest"),
        ],
    )
    def test_missing_role_account_or_realm_is_absent_without_a_warning(
        self, check_mode, account, name
    ):
        array = _Array()

        module = _task(
            array, check_mode=check_mode, state="absent", account=account, name=name
        )

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_not_called()
        assert array.writes() == []
        assert sorted(array.roles) == sorted(_Array.ROLES)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "account,name,stored",
        [
            (ACCOUNT, ROLE, FULL),
            ("ACME", "ANALYTICS", FULL),
            (" acme ", " analytics ", FULL),
            ("Realm1::Acme", "Analytics", RFULL),
            (" realm1::acme ", "analytics", RFULL),
        ],
    )
    def test_role_is_deleted_under_the_stored_name(
        self, check_mode, account, name, stored
    ):
        """Blanks around a name and another letter case name the role the
        array stores, and only that one is deleted"""
        array = _Array()

        module = _task(
            array, check_mode=check_mode, state="absent", account=account, name=name
        )

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        module.warn.assert_not_called()
        if check_mode:
            assert array.writes() == []
            assert sorted(array.roles) == sorted(_Array.ROLES)
        else:
            assert array.writes() == [
                ("delete_object_store_roles", {"names": [stored]})
            ]
            assert sorted(array.roles) == sorted(
                role for role in _Array.ROLES if role != stored
            )

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_delete_goes_to_the_array_that_was_read(self, check_mode):
        """Reads that carry a context are followed by a delete that carries
        it too"""
        array = _Array()
        array.fleet = ["array1", "array2"]

        module = _task(array, check_mode=check_mode, state="absent", context="array2")

        module.exit_json.assert_called_once_with(changed=True)
        array.blade.get_object_store_accounts.assert_called_once_with(
            names=[ACCOUNT], context_names=["array2"]
        )
        array.blade.get_object_store_roles.assert_called_once_with(
            names=[FULL], context_names=["array2"]
        )
        expected = [
            (
                "delete_object_store_roles",
                {"names": [FULL], "context_names": ["array2"]},
            )
        ]
        assert array.writes() == ([] if check_mode else expected)

    def test_delete_of_a_fleet_member_names_the_local_array(self):
        array = _Array()
        array.fleet = ["array1", "array2"]

        module = _task(array, state="absent")

        module.exit_json.assert_called_once_with(changed=True)
        assert array.writes() == [
            (
                "delete_object_store_roles",
                {"names": [FULL], "context_names": ["array1"]},
            )
        ]

    # ---------------- state=absent: what a removal does not look at ----------------

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("duration", ["5 fortnights", "30m", "13h", ""])
    @pytest.mark.parametrize("name,changed", [(ROLE, True), ("gone", False)])
    def test_duration_is_not_validated_for_a_removal(
        self, check_mode, duration, name, changed
    ):
        array = _Array()

        module = _task(
            array,
            check_mode=check_mode,
            state="absent",
            name=name,
            max_session_duration=duration,
        )

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=changed)
        module.warn.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("duration", ["5 fortnights", "30m", "13h"])
    def test_duration_is_still_validated_for_state_present(self, check_mode, duration):
        array = _Array()

        module = _task(
            array, check_mode=check_mode, state="present", max_session_duration=duration
        )

        assert "max_session_duration" in module.fail_json.call_args[1]["msg"]
        assert array.writes() == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_policy_options_are_not_looked_at_for_a_removal(self, check_mode):
        array = _Array()

        module = _task(
            array,
            check_mode=check_mode,
            state="absent",
            access_policies=["nosuch", "rep*"],
            remove_access_policies=["a,b", "", "rep*"],
            exclusive=True,
        )

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        module.warn.assert_not_called()
        array.blade.get_object_store_access_policies.assert_not_called()

    # ---------------- state=absent: older array, context, refused reads ----------------

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", [ROLE, "gone"])
    def test_absent_on_an_array_older_than_roles(self, check_mode, name):
        """Such an array has no object store role: nothing to delete and
        nothing is asked of it"""
        array = _Array()

        module = _task(
            array, check_mode=check_mode, too_old=True, state="absent", name=name
        )

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_not_called()
        assert array.blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_absent_with_a_context_on_an_older_array_still_fails(self, check_mode):
        array = _Array()

        module = _task(
            array, check_mode=check_mode, too_old=True, state="absent", context="array2"
        )

        module.exit_json.assert_not_called()
        assert "REST version not supported" in module.fail_json.call_args[1]["msg"]
        assert array.blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("state", ["absent", "present"])
    def test_context_that_is_not_in_the_fleet(self, check_mode, state):
        """Never 'absent, ok': the task fails and says which array is not in
        the fleet"""
        array = _Array()

        module = _task(array, check_mode=check_mode, state=state, context="array9")

        module.exit_json.assert_not_called()
        assert module.fail_json.call_args[1]["msg"] == (
            "Array array9 named in context is not in the fleet. "
            "Error: Cannot find array in fleet"
        )
        assert array.writes() == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("state", ["absent", "present"])
    @pytest.mark.parametrize("context", ["", "array2"])
    @pytest.mark.parametrize(
        "kind,message",
        [
            ("accounts", "Failed to look up object store account acme"),
            ("roles", "Failed to look up object store role acme/analytics"),
        ],
    )
    def test_read_refused_for_another_reason_keeps_its_message(
        self, check_mode, state, context, kind, message
    ):
        """Only 'does not exist' means absent"""
        array = _Array()
        array.fleet = ["array1", "array2"] if context else []
        array.refuse[kind] = "Operation not permitted."

        module = _task(array, check_mode=check_mode, state=state, context=context)

        module.exit_json.assert_not_called()
        assert module.fail_json.call_args[1]["msg"] == (
            message + ". Error: Operation not permitted."
        )
        assert array.writes() == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("state", ["absent", "present"])
    @pytest.mark.parametrize(
        "answer,reason",
        [
            (_refusal("Operation not permitted."), "Operation not permitted."),
            (_answer(), "the array returned no array."),
        ],
    )
    def test_fleet_member_that_does_not_give_its_name(
        self, check_mode, state, answer, reason
    ):
        """The read of the name of the array is checked: it fails the task
        with the reason and nothing else is read or changed"""
        array = _Array()
        array.fleet = ["array1", "array2"]
        array.blade.get_arrays.side_effect = None
        array.blade.get_arrays.return_value = answer

        module = _task(array, check_mode=check_mode, state=state)

        module.exit_json.assert_not_called()
        assert module.fail_json.call_args[1]["msg"] == (
            "Failed to get the name of the array. Error: " + reason
        )
        array.blade.get_object_store_accounts.assert_not_called()
        assert array.writes() == []

    def test_delete_refused_by_the_array_fails(self):
        array = _Array()
        array.refuse["delete"] = "Role is in use."

        module = _task(array, state="absent")

        module.exit_json.assert_not_called()
        assert module.fail_json.call_args[1]["msg"] == (
            "Failed to delete object store role acme/analytics. Error: Role is in use."
        )

    # ---------------- remove_access_policies ----------------

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "entry,reason",
        [
            ("rep*", LIST_OR_PATTERN),
            ("acme/rep*", LIST_OR_PATTERN),
            ("*", LIST_OR_PATTERN),
            ("pure:policy/*", LIST_OR_PATTERN),
            ("ac*/reports", LIST_OR_PATTERN),
            ("reports,billing", LIST_OR_PATTERN),
            ("reports,", LIST_OR_PATTERN),
            (",reports", LIST_OR_PATTERN),
            ("acme/reports,", LIST_OR_PATTERN),
            ("", EMPTY),
            ("  ", EMPTY),
            ("reports\nbilling", CONTROL_CHARACTER),
            ("acme/", EMPTY_PART),
            ("/reports", EMPTY_PART),
            ("::acme/reports", EMPTY_PART),
            ("realm1::/reports", EMPTY_PART),
            ("pure:policy/", EMPTY_PART),
        ],
    )
    def test_entry_that_names_no_policy_detaches_nothing(
        self, check_mode, entry, reason
    ):
        """Decided from the task alone: the entry is left out with one
        warning and is not looked up, although the array would answer a
        list or a pattern with policies that are attached to the role"""
        array = _Array()

        module = _task(array, check_mode=check_mode, remove_access_policies=[entry])

        module.fail_json.assert_not_called()
        module.warn.assert_called_once_with(_left_out_warning((reason, entry)))
        array.blade.get_object_store_access_policies.assert_not_called()
        assert array.writes() == []
        result = module.exit_json.call_args[1]
        assert result["changed"] is False
        assert result["role"]["access_policies"] == array.policies_of(FULL)
        assert array.policies_of(FULL) == [READ, "acme/reports", "acme/billing"]

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_entries_that_name_policies_are_detached_next_to_those_left_out(
        self, check_mode
    ):
        array = _Array()

        module = _task(
            array,
            check_mode=check_mode,
            remove_access_policies=["reports", "rep*", "nosuch", "", "bil*", READ],
        )

        module.fail_json.assert_not_called()
        module.warn.assert_called_once_with(
            _left_out_warning((LIST_OR_PATTERN, "rep*", "bil*"), (EMPTY, ""))
        )
        result = module.exit_json.call_args[1]
        assert result["changed"] is True
        assert result["role"]["access_policies"] == ["acme/billing"]
        expected = [
            (
                "delete_object_store_roles_object_store_access_policies",
                {"member_names": [FULL], "policy_names": [policy]},
            )
            for policy in ("acme/reports", READ)
        ]
        assert array.writes() == ([] if check_mode else expected)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "entry,asked",
        [
            ("nosuch", "acme/nosuch"),
            ("acme/nosuch", "acme/nosuch"),
            ("pure:policy/nosuch", "pure:policy/nosuch"),
            ("gone/reports", "gone/reports"),
            ("realm9::acme/reports", "realm9::acme/reports"),
            ("other/reports", "other/reports"),
            ("realm1::acme/reports", "realm1::acme/reports"),
        ],
    )
    def test_policy_that_is_not_there_or_of_another_account_detaches_nothing(
        self, check_mode, entry, asked
    ):
        """A policy that does not exist, or that belongs to another account,
        is not attached to the role: no change and no warning"""
        array = _Array()

        module = _task(array, check_mode=check_mode, remove_access_policies=[entry])

        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        array.blade.get_object_store_access_policies.assert_called_once_with(
            names=[asked]
        )
        assert array.writes() == []
        result = module.exit_json.call_args[1]
        assert result["changed"] is False
        assert result["role"]["access_policies"] == array.policies_of(FULL)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("entry", ["ACME/REPORTS", " reports ", "Reports"])
    def test_policy_in_another_spelling_is_detached_under_the_stored_name(
        self, check_mode, entry
    ):
        array = _Array()

        module = _task(array, check_mode=check_mode, remove_access_policies=[entry])

        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        result = module.exit_json.call_args[1]
        assert result["changed"] is True
        assert result["role"]["access_policies"] == [READ, "acme/billing"]
        expected = [
            (
                "delete_object_store_roles_object_store_access_policies",
                {"member_names": [FULL], "policy_names": ["acme/reports"]},
            )
        ]
        assert array.writes() == ([] if check_mode else expected)

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_detach_goes_to_the_array_that_was_read(self, check_mode):
        array = _Array()
        array.fleet = ["array1", "array2"]

        module = _task(
            array,
            check_mode=check_mode,
            remove_access_policies=[READ],
            context="array2",
        )

        assert module.exit_json.call_args[1]["changed"] is True
        expected = [
            (
                "delete_object_store_roles_object_store_access_policies",
                {
                    "member_names": [FULL],
                    "policy_names": [READ],
                    "context_names": ["array2"],
                },
            )
        ]
        assert array.writes() == ([] if check_mode else expected)

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_policy_lookup_refused_for_a_removal_still_fails(self, check_mode):
        """Only 'does not exist' means that a policy is not there"""
        array = _Array()
        array.refuse["policies"] = "Operation not permitted."

        module = _task(array, check_mode=check_mode, remove_access_policies=["nosuch"])

        module.exit_json.assert_not_called()
        assert module.fail_json.call_args[1]["msg"] == (
            "Failed to look up access policy acme/nosuch. "
            "Error: Operation not permitted."
        )
        assert array.writes() == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "entry,message",
        [
            ("nosuch", "Access policy acme/nosuch does not exist."),
            ("other/reports", "belongs to object store account other, not to acme."),
        ],
    )
    def test_policy_to_attach_must_still_exist_in_the_account(
        self, check_mode, entry, message
    ):
        """What a creating option names is checked as before"""
        array = _Array()

        module = _task(
            array,
            check_mode=check_mode,
            access_policies=[entry],
            remove_access_policies=["gone"],
        )

        module.exit_json.assert_not_called()
        module.warn.assert_not_called()
        assert message in module.fail_json.call_args[1]["msg"]
        assert array.writes() == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", [ROLE, "newrole"])
    @pytest.mark.parametrize("exclusive", [False, True])
    @pytest.mark.parametrize(
        "entries,shown",
        [
            (["pure:policy/*"], "pure:policy/*"),
            (["*"], "*"),
            (["bil*"], "bil*"),
            (["acme/bil*"], "acme/bil*"),
            (["ac*/billing"], "ac*/billing"),
            (["nosuch*"], "nosuch*"),
            ([READ, "acme/bil*"], "acme/bil*"),
            (["reports,billing"], "reports,billing"),
            (["acme/reports,acme/billing"], "acme/reports,acme/billing"),
            (["acme/billing,"], "acme/billing,"),
            ([",billing"], ",billing"),
            ([READ + "," + LIST], READ + "," + LIST),
        ],
    )
    def test_pattern_or_list_as_policy_to_attach_is_refused(
        self, check_mode, name, exclusive, entries, shown
    ):
        """The array answers a pattern or a list with the policies it
        matches. The first of them is not the policy of the task: nothing is
        attached, nothing is detached and nothing is looked up, for a role
        that exists and for a new one"""
        array = _Array()
        before = list(array.links)

        module = _task(
            array,
            check_mode=check_mode,
            name=name,
            access_policies=entries,
            exclusive=exclusive,
        )

        module.exit_json.assert_not_called()
        module.warn.assert_not_called()
        assert module.fail_json.call_args[1]["msg"] == (
            "Each entry of access_policies must be the name of one access "
            "policy: in {0} the array reads * as a pattern and a comma as a "
            "separator of names.".format(shown)
        )
        module.login.assert_not_called()
        assert array.blade.mock_calls == []
        assert array.links == before

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "account,name,option,shown",
        [
            (ACCOUNT, "an*", "name must be the name of one role", "an*"),
            (ACCOUNT, "analytics*", "name must be the name of one role", "analytics*"),
            (ACCOUNT, "*", "name must be the name of one role", "*"),
            (
                "ac*",
                ROLE,
                "account must be the name of one object store account",
                "ac*",
            ),
            ("*", ROLE, "account must be the name of one object store account", "*"),
            (
                "realm1::ac*",
                ROLE,
                "account must be the name of one object store account",
                "realm1::ac*",
            ),
            (
                "realm*::acme",
                ROLE,
                "account must be the name of one object store account",
                "realm*::acme",
            ),
        ],
    )
    @pytest.mark.parametrize(
        "options",
        [
            {"exclusive": True},
            {"remove_access_policies": ["reports"]},
            {"max_session_duration": "2h"},
            {"access_policies": ["billing"]},
            {},
        ],
    )
    def test_pattern_as_account_or_name_is_refused_for_state_present(
        self, check_mode, account, name, option, shown, options
    ):
        """The array answers a pattern with the accounts and roles it
        matches. None of them is the role of the task: no policy is detached
        or attached, no role is changed, nothing is read"""
        array = _Array()
        before = list(array.links)

        module = _task(
            array, check_mode=check_mode, account=account, name=name, **options
        )

        module.exit_json.assert_not_called()
        module.warn.assert_not_called()
        assert module.fail_json.call_args[1]["msg"] == (
            "{0}: in {1} the array reads * as a pattern.".format(option, shown)
        )
        module.login.assert_not_called()
        assert array.blade.mock_calls == []
        assert array.links == before

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_names_with_a_colon_and_a_slash_are_names(self, check_mode):
        """pure:policy/name, account/policy and realm::account/policy are the
        names of one policy each"""
        array = _Array()

        module = _task(
            array,
            check_mode=check_mode,
            account=RACCOUNT,
            name=ROLE,
            access_policies=[LIST],
            remove_access_policies=["realm1::acme/reports", READ],
        )

        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True
        assert module.exit_json.call_args[1]["role"]["access_policies"] == [LIST]

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_comma_in_a_role_name_is_left_to_the_array_for_state_present(
        self, check_mode
    ):
        """A comma is a character the array allows in a role name: a task
        that creates sends the name as given"""
        array = _Array()

        module = _task(array, check_mode=check_mode, name="a+b=c,d.e@f_g-h")

        module.warn.assert_not_called()
        lookups = array.blade.get_object_store_roles.mock_calls
        assert lookups[0].kwargs == {"names": ["acme/a+b=c,d.e@f_g-h"]}
        assert module.fail_json.call_args is None or "the array reads" not in (
            module.fail_json.call_args[1]["msg"]
        )

    def test_new_role_with_entries_that_name_no_policy_is_created(self):
        """A task that creates is not ended by what it would detach"""
        array = _Array()

        module = _task(array, name="newrole", remove_access_policies=["rep*", "nosuch"])

        module.fail_json.assert_not_called()
        module.warn.assert_called_once_with(
            _left_out_warning((LIST_OR_PATTERN, "rep*"))
        )
        assert [write[0] for write in array.writes()] == ["post_object_store_roles"]
        assert module.exit_json.call_args[1]["changed"] is True
