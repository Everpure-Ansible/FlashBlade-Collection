# Copyright: (c) 2026, Everpure Ansible Team <pure-ansible-team@everpuredata.com>
# GNU General Public License v3.0+ (see COPYING.GPLv3 or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Unit tests for purefb_resource_access module."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import sys
import multiprocessing
import ctypes
import re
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

from plugins.modules import purefb_resource_access as resource_access
from plugins.modules.purefb_resource_access import (
    main,
    get_resource_access,
    delete_resource_access,
)


class TestPurefbResourceAccess:
    """Test cases for purefb_resource_access module"""

    @patch("plugins.modules.purefb_resource_access.get_resource_access")
    @patch("plugins.modules.purefb_resource_access.LooseVersion")
    @patch("plugins.modules.purefb_resource_access.get_system")
    @patch("plugins.modules.purefb_resource_access.AnsibleModule")
    def test_main_create_resource_access(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_loose_version,
        mock_get_resource_access,
    ):
        """Test creating a resource access"""
        # Setup mock module
        mock_module = Mock()
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.fail_json = Mock(side_effect=SystemExit)
        mock_module.params = {
            "resource_type": "dns",
            "resource_name": "management",
            "scope_type": "realms",
            "scope_name": "test-realm",
            "state": "present",
        }
        mock_module.check_mode = False
        mock_ansible_module.return_value = mock_module

        # Mock blade
        mock_blade = Mock()
        mock_blade.get_versions.return_value.items = ["2.19"]
        mock_get_system.return_value = mock_blade

        # Mock API version check
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)

        # Resource Access doesn't exist
        mock_get_resource_access.return_value = False, None

        # Mock successful resource access
        mock_post_response = Mock()
        mock_post_response.status_code = 200
        mock_blade.post_resource_accesses_batch.return_value = mock_post_response

        try:
            main()
        except SystemExit:
            pass

        # Verify post_resource_accesses_batch was called
        mock_blade.post_resource_accesses_batch.assert_called_once()

        kwargs = mock_blade.post_resource_accesses_batch.call_args.kwargs
        assert "items" in kwargs
        assert len(kwargs["items"]) == 1
        # Verify exit_json wa called with changed=True
        mock_module.exit_json.assert_called_once()
        call_args = mock_module.exit_json.call_args[1]
        assert call_args["changed"] is True

    @patch("plugins.modules.purefb_resource_access.get_resource_access")
    @patch("plugins.modules.purefb_resource_access.LooseVersion")
    @patch("plugins.modules.purefb_resource_access.get_system")
    @patch("plugins.modules.purefb_resource_access.AnsibleModule")
    def test_main_delete_resource_access(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_loose_version,
        mock_get_resource_access,
    ):
        """Test deleting a resource access"""
        # Setup mock module
        mock_module = Mock()
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.fail_json = Mock(side_effect=SystemExit)
        mock_module.params = {
            "resource_type": "dns",
            "resource_name": "management",
            "scope_type": "realms",
            "scope_name": "test-realm",
            "state": "absent",
        }
        mock_module.check_mode = False
        mock_ansible_module.return_value = mock_module

        # Mock blade
        mock_blade = Mock()
        mock_blade.get_versions.return_value.items = ["2.19"]
        mock_get_system.return_value = mock_blade

        # Mock API version check
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)

        # Resource Access exist
        mock_get_resource_access.return_value = True, "1234"

        # Mock successful resource access deletion
        mock_delete_response = Mock()
        mock_delete_response.status_code = 200
        mock_blade.delete_resource_accesses.return_value = mock_delete_response

        # Call main
        try:
            main()
        except SystemExit:
            pass

        # Verify delete_resource_accesses was called
        mock_blade.delete_resource_accesses.assert_called_once()

        # Verify exit_json wa called with changed=True
        mock_module.exit_json.assert_called_once()
        call_args = mock_module.exit_json.call_args[1]
        assert call_args["changed"] is True

    def test_get_resource_access(self):
        """Test get_resource_access function"""
        # Setup mock module
        mock_module = Mock()
        mock_module.params = {
            "resource_type": "dns",
            "resource_name": "management",
            "scope_type": "realms",
            "scope_name": "test-realm",
            "state": "present",
        }

        # Setup mock blade
        mock_blade = Mock()
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.items = [mock_module]

        mock_blade.get_resource_accesses.return_value = mock_response

        get_resource_access(mock_module, mock_blade)
        # Filter search

        filter_string = (
            "resource.resource_type='"
            + "dns"
            + "' and scope.name='"
            + "test-realm"
            + "' and scope.resource_type='"
            + "realms"
            + "'"
        )

        mock_blade.get_resource_accesses.assert_called_once_with(filter=filter_string)

    def test_delete_resource_access(self):
        """Test delete_resource_access function"""
        # Setup mock module
        mock_module = Mock()
        mock_module.params = {
            "resource_type": "dns",
            "resource_name": "management",
            "scope_type": "realms",
            "scope_name": "test-realm",
        }
        mock_module.check_mode = False

        # Setup mock blade
        mock_blade = Mock()
        mock_response = Mock()
        mock_response.status_code = 200
        mock_blade.delete_resource_accesses.return_value = mock_response

        # Call delete_resource_access
        delete_resource_access(mock_module, mock_blade, access_id="1234")

        # Verify delete_resource_accesses was called with correct ID
        mock_blade.delete_resource_accesses.assert_called_once_with(ids=["1234"])


MODULE = "plugins.modules.purefb_resource_access"
OIDC = "sso/oidc/idps"
SAML = "sso/saml2/idps"
ACCESS_ID = "10314f42-020d-7080-8013-000000000001"
ACCESS_ID_2 = "10314f42-020d-7080-8013-000000000002"
IDP_ID = "10314f42-020d-7080-8013-0000000000a1"
REALM_ID = "10314f42-020d-7080-8013-0000000000b1"

# What a Purity//FB 4.8 array answers
ERR_NO_IDP = "Sso OIDC IdP configuration does not exist."
ERR_IN_USE = (
    "Resource access cannot be deleted while " + IDP_ID + " 'SsoOidc' is in use"
    " by trust policies."
)
ERR_BAD_TYPE = "Invalid resource type: telemetry-targets"


def _params(**overrides):
    params = {
        "resource_type": OIDC,
        "resource_name": "okta",
        "scope_type": "realms",
        "scope_name": "realm1",
        "state": "present",
    }
    params.update(overrides)
    return params


def _module(params, check_mode=False):
    module = Mock()
    module.exit_json = Mock(side_effect=SystemExit)
    module.fail_json = Mock(side_effect=SystemExit)
    module.params = params
    module.check_mode = check_mode
    return module


def _reference(name, resource_type, ref_id):
    ref = Mock(spec=["id", "name", "resource_type"])
    ref.id = ref_id
    ref.name = name
    ref.resource_type = resource_type
    return ref


def _access(access_id, resource_name, resource_type=OIDC, scope_name="realm1"):
    """A resource access as the array returns it: an id and two references"""
    access = Mock(spec=["id", "resource", "scope"])
    access.id = access_id
    access.resource = _reference(resource_name, resource_type, IDP_ID)
    access.scope = _reference(scope_name, "realms", REALM_ID)
    return access


def _listing(items=None):
    """A valid GET response; the filter leaves one resource type and one scope"""
    items = items or []
    res = Mock(spec=["status_code", "items", "total_item_count"])
    res.status_code = 200
    res.items = items
    res.total_item_count = len(items)
    return res


def _valid():
    res = Mock(spec=["status_code", "items"])
    res.status_code = 200
    res.items = []
    return res


def _error(message, status_code=400):
    """An error response carrying the message of the array"""
    err = Mock(spec=["context", "message"])
    err.context = None
    err.message = message
    res = Mock(spec=["status_code", "errors"])
    res.status_code = status_code
    res.errors = [err]
    return res


def _error_message(response, default="Unknown error"):
    """What module_utils.common.get_error_message does (it is mocked here)"""
    if hasattr(response, "errors") and response.errors:
        errors = list(response.errors)
        if errors:
            return errors[0].message
    return default


def _version(value):
    return tuple(int(part) for part in value.split("."))


# The read that finds a realm or a shareable resource by name, and what a
# Purity//FB 4.8 array answers to it for a name it does not hold
NAME_READS = {
    "realms": ("get_realms", "Realm does not exist."),
    "subnets": ("get_subnets", "Subnet does not exist."),
    "dns": ("get_dns", "DNS does not exist."),
    "targets": ("get_targets", "Target does not exist."),
    OIDC: ("get_sso_oidc_idps", ERR_NO_IDP),
    SAML: ("get_sso_saml2_idps", "SsoSaml2 configuration does not exist."),
}


def _named(name, destroyed=None):
    """An object as a read by name returns it; a realm says if it is destroyed"""
    if destroyed is None:
        item = Mock(spec=["id", "name"])
    else:
        item = Mock(spec=["id", "name", "destroyed"])
        item.destroyed = destroyed
    item.id = IDP_ID
    item.name = name
    return item


def _name_read(held, missing, exact=False):
    """A read by name as the array serves it

    A name is found whatever its case, a SAML2 identity provider only in its
    own case, and a name the array does not hold is an error response, not
    an empty list.
    """

    def read(names=None):
        for item in held:
            if item.name == names[0]:
                return _listing([item])
            if not exact and item.name.lower() == names[0].lower():
                return _listing([item])
        return _error(missing)

    return Mock(side_effect=read)


def _blade(accesses=None, post=None, delete=None, held=None):
    """An array that holds realm1 and the OIDC provider okta, or what held says"""
    blade = Mock()
    blade.get_resource_accesses.return_value = _listing(accesses)
    blade.post_resource_accesses_batch.return_value = post or _valid()
    blade.delete_resource_accesses.return_value = delete or _valid()
    if held is None:
        held = {"realms": ["realm1"], OIDC: ["okta"]}
    for resource_type, (method, missing) in NAME_READS.items():
        items = [
            _named(name, destroyed=False if resource_type == "realms" else None)
            for name in held.get(resource_type, [])
        ]
        setattr(blade, method, _name_read(items, missing, resource_type == SAML))
    return blade


def _run(params, blade, check_mode=False, api_version="2.30", connect=None):
    """Run main() with the SDK model and the module_utils helpers stood in

    connect stands in for the login to the array.
    """
    module = _module(params, check_mode)
    if connect is None:
        connect = Mock()
    connect.return_value = blade
    with patch(MODULE + ".AnsibleModule", return_value=module), patch(
        MODULE + ".get_system", connect
    ), patch(MODULE + ".get_rest_api_version", return_value=api_version), patch(
        MODULE + ".LooseVersion", side_effect=_version
    ), patch(
        MODULE + ".get_error_message", side_effect=_error_message
    ), patch(
        MODULE + ".ResourceAccessPost", side_effect=lambda **kwargs: kwargs
    ):
        try:
            main()
        except SystemExit:
            pass
    return module


def _filter(resource_type, scope_name):
    return (
        "resource.resource_type='{0}' and scope.name='{1}'"
        " and scope.resource_type='realms'".format(resource_type, scope_name)
    )


class TestResourceAccessFailureMessages:
    """Every failure names the resource type, the resource and the scope"""

    def test_create_failure_names_both_ends(self):
        blade = _blade(post=_error(ERR_BAD_TYPE))
        module = _run(
            _params(resource_type="telemetry-targets", resource_name="tt1"), blade
        )

        blade.post_resource_accesses_batch.assert_called_once()
        module.fail_json.assert_called_once_with(
            msg="Create resource access between realms realm1 and"
            " telemetry-targets tt1 failed. Error: " + ERR_BAD_TYPE
        )
        module.exit_json.assert_not_called()

    def test_create_failure_realm_qualified_name_gets_hint(self):
        # the provider is shared under its array-level name; the array does not
        # find it under the realm-qualified one
        blade = _blade(accesses=[_access(ACCESS_ID, "okta")], post=_error(ERR_NO_IDP))
        module = _run(_params(resource_name="realm1::okta"), blade)

        blade.post_resource_accesses_batch.assert_called_once()
        module.fail_json.assert_called_once_with(
            msg="Create resource access between realms realm1 and sso/oidc/idps"
            " realm1::okta failed. Error: " + ERR_NO_IDP + " An array-level"
            " resource is shared under its own name, without a realm prefix."
        )
        module.exit_json.assert_not_called()

    def test_hint_follows_an_error_without_a_full_stop(self):
        blade = _blade(post=_error(ERR_BAD_TYPE))
        module = _run(
            _params(resource_type="telemetry-targets", resource_name="realm1::tt1"),
            blade,
        )

        module.fail_json.assert_called_once_with(
            msg="Create resource access between realms realm1 and"
            " telemetry-targets realm1::tt1 failed. Error: " + ERR_BAD_TYPE + "."
            " An array-level resource is shared under its own name, without a"
            " realm prefix."
        )

    def test_delete_failure_names_both_ends(self):
        blade = _blade(accesses=[_access(ACCESS_ID, "okta")], delete=_error(ERR_IN_USE))
        module = _run(_params(state="absent"), blade)

        blade.delete_resource_accesses.assert_called_once_with(ids=[ACCESS_ID])
        module.fail_json.assert_called_once_with(
            msg="Delete resource access between realms realm1 and sso/oidc/idps"
            " okta failed. Error: " + ERR_IN_USE
        )
        module.exit_json.assert_not_called()

    def test_access_text(self):
        module = _module(_params(resource_name="realm1::okta"))
        assert (
            resource_access._access_text(module)
            == "realms realm1 and sso/oidc/idps realm1::okta"
        )

    def test_hint_only_for_a_realm_prefix_in_a_realm_scope(self):
        hint = resource_access._realm_prefix_hint
        assert (
            hint(_module(_params(resource_name="realm1::okta")))
            == resource_access.REALM_PREFIX_HINT
        )
        assert hint(_module(_params())) == ""
        # the scope types are defined by the array; any other one gets no hint
        other = _params(resource_name="realm1::okta", scope_type="other-scope")
        assert hint(_module(other)) == ""


class TestResourceAccessOidcShare:
    """An OIDC identity provider shared with a realm"""

    def test_share_creates_the_access(self):
        blade = _blade()
        module = _run(_params(), blade)

        blade.get_resource_accesses.assert_called_once_with(
            filter=_filter(OIDC, "realm1")
        )
        blade.post_resource_accesses_batch.assert_called_once_with(
            items=[
                {
                    "resource": {"name": "okta", "resource_type": OIDC},
                    "scope": {"name": "realm1", "resource_type": "realms"},
                }
            ]
        )
        module.exit_json.assert_called_once_with(changed=True)
        module.fail_json.assert_not_called()

    def test_share_again_is_unchanged(self):
        blade = _blade(accesses=[_access(ACCESS_ID, "okta")])
        module = _run(_params(), blade)

        blade.post_resource_accesses_batch.assert_not_called()
        blade.delete_resource_accesses.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_share_check_mode_sends_nothing(self):
        blade = _blade()
        module = _run(_params(), blade, check_mode=True)

        blade.post_resource_accesses_batch.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    def test_revoke_deletes_by_id(self):
        blade = _blade(accesses=[_access(ACCESS_ID, "okta")])
        module = _run(_params(state="absent"), blade)

        blade.delete_resource_accesses.assert_called_once_with(ids=[ACCESS_ID])
        blade.post_resource_accesses_batch.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        module.fail_json.assert_not_called()

    def test_revoke_again_is_unchanged(self):
        blade = _blade()
        module = _run(_params(state="absent"), blade)

        blade.delete_resource_accesses.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_revoke_check_mode_sends_nothing(self):
        blade = _blade(accesses=[_access(ACCESS_ID, "okta")])
        module = _run(_params(state="absent"), blade, check_mode=True)

        blade.delete_resource_accesses.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    def test_lookup_matches_the_exact_resource_name(self):
        blade = _blade(
            accesses=[_access(ACCESS_ID, "okta"), _access(ACCESS_ID_2, "okta-prod")]
        )

        found = get_resource_access(_module(_params(resource_name="okta-prod")), blade)
        assert found == (True, ACCESS_ID_2)
        # the access is listed under the array-level name of the provider
        missing = get_resource_access(
            _module(_params(resource_name="realm1::okta")), blade
        )
        assert missing == (False, False)

    def test_revoke_realm_qualified_name_is_unchanged(self):
        blade = _blade(accesses=[_access(ACCESS_ID, "okta")])
        module = _run(_params(resource_name="realm1::okta", state="absent"), blade)

        blade.delete_resource_accesses.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)


class TestResourceAccessNameCase:
    """An existing resource access is found whatever the case of the name

    Purity//FB 4.8 refuses to create OKTA beside okta ("... with the given
    name already exists."), answers a GET of OKTA with the provider okta and
    lists a resource access under the name the resource was created with.
    """

    def test_share_under_another_case_is_unchanged(self):
        blade = _blade(accesses=[_access(ACCESS_ID, "okta")])
        module = _run(_params(resource_name="OKTA"), blade)

        blade.post_resource_accesses_batch.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.fail_json.assert_not_called()

    def test_share_under_another_case_check_mode_is_unchanged(self):
        blade = _blade(accesses=[_access(ACCESS_ID, "Okta")])
        module = _run(_params(resource_name="okta"), blade, check_mode=True)

        blade.post_resource_accesses_batch.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_revoke_under_another_case_deletes_the_access(self):
        blade = _blade(
            accesses=[_access(ACCESS_ID, "Data-Net", resource_type="subnets")]
        )
        module = _run(
            _params(resource_type="subnets", resource_name="data-net", state="absent"),
            blade,
        )

        blade.delete_resource_accesses.assert_called_once_with(ids=[ACCESS_ID])
        module.exit_json.assert_called_once_with(changed=True)
        module.fail_json.assert_not_called()

    def test_revoke_under_another_case_check_mode_predicts_the_change(self):
        blade = _blade(accesses=[_access(ACCESS_ID, "okta")])
        module = _run(
            _params(resource_name="OKTA", state="absent"), blade, check_mode=True
        )

        blade.delete_resource_accesses.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    def test_the_exact_spelling_wins(self):
        blade = _blade(
            accesses=[_access(ACCESS_ID, "OKTA"), _access(ACCESS_ID_2, "okta")]
        )

        found = get_resource_access(_module(_params(resource_name="okta")), blade)
        assert found == (True, ACCESS_ID_2)
        found = get_resource_access(_module(_params(resource_name="Okta")), blade)
        assert found == (True, ACCESS_ID)

    def test_another_name_is_still_another_resource(self):
        blade = _blade(accesses=[_access(ACCESS_ID, "okta-prod")])

        missing = get_resource_access(_module(_params(resource_name="OKTA")), blade)
        assert missing == (False, False)


class TestResourceAccessArrayLevelRegression:
    """Subnets and DNS configurations are shared as before"""

    def test_dns_share_request(self):
        blade = _blade()
        module = _run(_params(resource_type="dns", resource_name="management"), blade)

        blade.get_resource_accesses.assert_called_once_with(
            filter=_filter("dns", "realm1")
        )
        blade.post_resource_accesses_batch.assert_called_once_with(
            items=[
                {
                    "resource": {"name": "management", "resource_type": "dns"},
                    "scope": {"name": "realm1", "resource_type": "realms"},
                }
            ]
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_subnet_revoke_request(self):
        blade = _blade(
            accesses=[_access(ACCESS_ID, "subnet_foo", resource_type="subnets")]
        )
        module = _run(
            _params(
                resource_type="subnets", resource_name="subnet_foo", state="absent"
            ),
            blade,
        )

        blade.get_resource_accesses.assert_called_once_with(
            filter=_filter("subnets", "realm1")
        )
        blade.delete_resource_accesses.assert_called_once_with(ids=[ACCESS_ID])
        module.exit_json.assert_called_once_with(changed=True)

    def test_access_of_another_resource_is_left_alone(self):
        blade = _blade(
            accesses=[_access(ACCESS_ID, "subnet_bar", resource_type="subnets")]
        )
        module = _run(
            _params(
                resource_type="subnets", resource_name="subnet_foo", state="absent"
            ),
            blade,
        )

        blade.delete_resource_accesses.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_rest_version_gate(self):
        blade = _blade()
        module = _run(_params(), blade, api_version="2.18")

        module.fail_json.assert_called_once_with(
            msg="Resource Access is not supported. Purity//FB 4.6.1, or higher,"
            " is required."
        )
        blade.get_resource_accesses.assert_not_called()
        blade.post_resource_accesses_batch.assert_not_called()

    def test_first_supported_rest_version(self):
        blade = _blade()
        module = _run(_params(), blade, api_version="2.19")

        module.fail_json.assert_not_called()
        blade.post_resource_accesses_batch.assert_called_once()
        module.exit_json.assert_called_once_with(changed=True)


# What the array answers when it does not serve the read of the resource accesses
ERR_NOT_PERMITTED = "Operation not permitted."
ERR_RESTARTING = (
    "Services are restarting and most operations are not available. This may"
    " take some time. Try again later."
)
GET_FAILED = "Get resource access between realms realm1 and sso/oidc/idps okta failed."


def _blade_refusing_the_read(lookup, post=None):
    """The GET answers an error response, which has no items and no count"""
    blade = _blade(post=post)
    blade.get_resource_accesses.return_value = lookup
    return blade


class TestResourceAccessFailedRead:
    """A read the array refuses does not mean that nothing is shared

    Purity//FB 4.8 answers 400 "Operation not permitted." to an administrator
    whose management access is limited to a realm.
    """

    def test_revoke_fails_instead_of_reporting_no_change(self):
        blade = _blade_refusing_the_read(_error(ERR_NOT_PERMITTED))
        module = _run(_params(state="absent"), blade)

        module.fail_json.assert_called_once_with(
            msg=GET_FAILED + " Error: " + ERR_NOT_PERMITTED
        )
        module.exit_json.assert_not_called()
        blade.delete_resource_accesses.assert_not_called()
        blade.post_resource_accesses_batch.assert_not_called()

    def test_revoke_check_mode_fails_too(self):
        blade = _blade_refusing_the_read(_error(ERR_NOT_PERMITTED))
        module = _run(_params(state="absent"), blade, check_mode=True)

        module.fail_json.assert_called_once_with(
            msg=GET_FAILED + " Error: " + ERR_NOT_PERMITTED
        )
        module.exit_json.assert_not_called()
        blade.delete_resource_accesses.assert_not_called()

    def test_revoke_fails_while_the_services_restart(self):
        blade = _blade_refusing_the_read(_error(ERR_RESTARTING, status_code=503))
        module = _run(_params(state="absent"), blade)

        module.fail_json.assert_called_once_with(
            msg=GET_FAILED + " Error: " + ERR_RESTARTING
        )
        module.exit_json.assert_not_called()
        blade.delete_resource_accesses.assert_not_called()

    def test_share_check_mode_fails_instead_of_predicting_a_change(self):
        blade = _blade_refusing_the_read(_error(ERR_NOT_PERMITTED))
        module = _run(_params(), blade, check_mode=True)

        module.fail_json.assert_called_once_with(
            msg=GET_FAILED + " Error: " + ERR_NOT_PERMITTED
        )
        module.exit_json.assert_not_called()
        blade.post_resource_accesses_batch.assert_not_called()

    def test_share_is_still_sent_and_the_array_decides(self):
        blade = _blade_refusing_the_read(
            _error(ERR_NOT_PERMITTED), post=_error(ERR_NOT_PERMITTED)
        )
        module = _run(_params(), blade)

        blade.post_resource_accesses_batch.assert_called_once_with(
            items=[
                {
                    "resource": {"name": "okta", "resource_type": OIDC},
                    "scope": {"name": "realm1", "resource_type": "realms"},
                }
            ]
        )
        module.fail_json.assert_called_once_with(
            msg="Create resource access between realms realm1 and sso/oidc/idps"
            " okta failed. Error: " + ERR_NOT_PERMITTED
        )
        module.exit_json.assert_not_called()

    def test_share_the_array_accepts_is_reported_as_changed(self):
        blade = _blade_refusing_the_read(_error(ERR_RESTARTING, status_code=503))
        module = _run(_params(), blade)

        blade.post_resource_accesses_batch.assert_called_once()
        module.exit_json.assert_called_once_with(changed=True)
        module.fail_json.assert_not_called()

    def test_read_that_matches_nothing_is_not_a_failure(self):
        # a filter that matches nothing answers 200 with an empty list
        blade = _blade()
        module = _run(_params(state="absent"), blade, check_mode=True)

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)


WOULD_FAIL = "Create resource access between {0} would fail. {1}"
NOT_VERIFIED = (
    "Check mode did not verify the resource access between {0}: {1} The array"
    " decides when the request is sent."
)
# One resource of each type the array shares with a realm
SHAREABLE = [
    ("subnets", "Data-Net"),
    ("dns", "dns1"),
    ("targets", "target1"),
    (OIDC, "okta"),
    (SAML, "Saml1"),
]


def _check(params, held, **reads):
    """Run a share in check mode on an array that holds what held says

    A keyword names a read and the response it gives instead.
    """
    blade = _blade(held=held)
    for method, response in reads.items():
        setattr(blade, method, Mock(return_value=response))
    return blade, _run(params, blade, check_mode=True)


def _nothing_sent(blade):
    blade.post_resource_accesses_batch.assert_not_called()
    blade.delete_resource_accesses.assert_not_called()


class TestResourceAccessCheckModeRefusals:
    """Check mode fails for a share the array would refuse

    Purity//FB 4.8 answers a create that names a realm or a resource it does
    not hold with the error it gives to a read of that name, and it finds
    both only under the names as it holds them.
    """

    @pytest.mark.parametrize("resource_type, resource_name", SHAREABLE)
    def test_resource_the_array_does_not_hold(self, resource_type, resource_name):
        params = _params(resource_type=resource_type, resource_name=resource_name)
        blade, module = _check(params, {"realms": ["realm1"]})

        method, missing = NAME_READS[resource_type]
        getattr(blade, method).assert_called_once_with(names=[resource_name])
        module.fail_json.assert_called_once_with(
            msg=WOULD_FAIL.format(
                "realms realm1 and {0} {1}".format(resource_type, resource_name),
                "Error: " + missing,
            )
        )
        module.exit_json.assert_not_called()
        _nothing_sent(blade)

    def test_realm_the_array_does_not_hold(self):
        params = _params(resource_type="dns", resource_name="dns1", scope_name="r2")
        blade, module = _check(params, {"realms": ["realm1"], "dns": ["dns1"]})

        blade.get_realms.assert_called_once_with(names=["r2"])
        module.fail_json.assert_called_once_with(
            msg=WOULD_FAIL.format(
                "realms r2 and dns dns1", "Error: Realm does not exist."
            )
        )
        module.exit_json.assert_not_called()
        _nothing_sent(blade)

    def test_realm_qualified_resource_name_gets_the_hint(self):
        params = _params(resource_name="realm1::okta")
        blade, module = _check(params, {"realms": ["realm1"], OIDC: ["okta"]})

        module.fail_json.assert_called_once_with(
            msg=WOULD_FAIL.format(
                "realms realm1 and sso/oidc/idps realm1::okta",
                "Error: " + ERR_NO_IDP + " " + resource_access.REALM_PREFIX_HINT,
            )
        )
        module.exit_json.assert_not_called()
        _nothing_sent(blade)

    def test_realm_named_in_another_case(self):
        params = _params(scope_name="REALM1")
        blade, module = _check(params, {"realms": ["realm1"], OIDC: ["okta"]})

        module.fail_json.assert_called_once_with(
            msg=WOULD_FAIL.format(
                "realms REALM1 and sso/oidc/idps okta",
                "The array holds realms REALM1 as realm1 and creates a resource"
                " access only under the name as it holds it.",
            )
        )
        module.exit_json.assert_not_called()
        _nothing_sent(blade)

    @pytest.mark.parametrize(
        "resource_type, held_name",
        [
            ("subnets", "Data-Net"),
            ("dns", "dns1"),
            ("targets", "target1"),
            (OIDC, "okta"),
        ],
    )
    def test_resource_named_in_another_case(self, resource_type, held_name):
        given = held_name.upper()
        params = _params(resource_type=resource_type, resource_name=given)
        blade, module = _check(
            params, {"realms": ["realm1"], resource_type: [held_name]}
        )

        module.fail_json.assert_called_once_with(
            msg=WOULD_FAIL.format(
                "realms realm1 and {0} {1}".format(resource_type, given),
                "The array holds {0} {1} as {2} and creates a resource access"
                " only under the name as it holds it.".format(
                    resource_type, given, held_name
                ),
            )
        )
        module.exit_json.assert_not_called()
        _nothing_sent(blade)

    def test_subnet_named_in_lower_case(self):
        # the array reads data-net and answers with the subnet Data-Net, but
        # refuses to share data-net: "Subnet does not exist."
        params = _params(resource_type="subnets", resource_name="data-net")
        blade, module = _check(params, {"realms": ["realm1"], "subnets": ["Data-Net"]})

        blade.get_subnets.assert_called_once_with(names=["data-net"])
        module.fail_json.assert_called_once_with(
            msg=WOULD_FAIL.format(
                "realms realm1 and subnets data-net",
                "The array holds subnets data-net as Data-Net and creates a"
                " resource access only under the name as it holds it.",
            )
        )
        module.warn.assert_not_called()
        module.exit_json.assert_not_called()
        _nothing_sent(blade)

    def test_saml_provider_is_read_in_its_own_case(self):
        params = _params(resource_type=SAML, resource_name="saml1")
        blade, module = _check(params, {"realms": ["realm1"], SAML: ["Saml1"]})

        module.fail_json.assert_called_once_with(
            msg=WOULD_FAIL.format(
                "realms realm1 and sso/saml2/idps saml1",
                "Error: SsoSaml2 configuration does not exist.",
            )
        )
        module.exit_json.assert_not_called()

    def test_missing_realm_fails_for_any_resource_type(self):
        params = _params(
            resource_type="telemetry-targets", resource_name="tt1", scope_name="r2"
        )
        blade, module = _check(params, {"realms": ["realm1"]})

        module.fail_json.assert_called_once_with(
            msg=WOULD_FAIL.format(
                "realms r2 and telemetry-targets tt1", "Error: Realm does not exist."
            )
        )
        module.warn.assert_not_called()
        module.exit_json.assert_not_called()


class TestResourceAccessCheckModePredictions:
    """Check mode predicts the share when the array holds both ends

    What the reads do not settle is left to the array and reported with a
    warning; it never fails a share the array might accept.
    """

    @pytest.mark.parametrize("resource_type, resource_name", SHAREABLE)
    def test_realm_and_resource_are_held(self, resource_type, resource_name):
        params = _params(resource_type=resource_type, resource_name=resource_name)
        blade, module = _check(
            params, {"realms": ["realm1"], resource_type: [resource_name]}
        )

        blade.get_realms.assert_called_once_with(names=["realm1"])
        getattr(blade, NAME_READS[resource_type][0]).assert_called_once_with(
            names=[resource_name]
        )
        module.exit_json.assert_called_once_with(changed=True)
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        _nothing_sent(blade)

    def test_another_case_of_a_type_not_known_as_exact_is_a_warning(self):
        # a read that finds a SAML2 identity provider under another case
        # does not say what a create does with that name: nothing is refused
        module = _module(_params(resource_type=SAML, resource_name="saml1"))
        resource_access._check_name_as_held(module, SAML, "saml1", _named("SAML1"))

        module.warn.assert_called_once_with(
            NOT_VERIFIED.format(
                "realms realm1 and sso/saml2/idps saml1",
                "the array holds sso/saml2/idps saml1 as SAML1 and may"
                " not find it under another case.",
            )
        )
        module.fail_json.assert_not_called()

    def test_name_as_the_array_holds_it_is_not_reported(self):
        module = _module(_params(resource_type="subnets", resource_name="Data-Net"))
        resource_access._check_name_as_held(
            module, "subnets", "Data-Net", _named("Data-Net")
        )

        module.warn.assert_not_called()
        module.fail_json.assert_not_called()

    def test_resource_type_the_module_does_not_know(self):
        params = _params(resource_type="telemetry-targets", resource_name="tt1")
        blade, module = _check(params, {"realms": ["realm1"]})

        blade.get_realms.assert_called_once_with(names=["realm1"])
        module.warn.assert_called_once_with(
            NOT_VERIFIED.format(
                "realms realm1 and telemetry-targets tt1",
                "the module can only check a resource of type dns,"
                " sso/oidc/idps, sso/saml2/idps, subnets, targets.",
            )
        )
        module.exit_json.assert_called_once_with(changed=True)
        module.fail_json.assert_not_called()
        _nothing_sent(blade)

    def test_scope_type_the_module_does_not_know(self):
        params = _params(scope_type="other-scope")
        blade, module = _check(params, {})

        blade.get_realms.assert_not_called()
        blade.get_sso_oidc_idps.assert_not_called()
        module.warn.assert_called_once_with(
            NOT_VERIFIED.format(
                "other-scope realm1 and sso/oidc/idps okta",
                "the module can only check a scope of type realms.",
            )
        )
        module.exit_json.assert_called_once_with(changed=True)
        module.fail_json.assert_not_called()

    def test_destroyed_realm(self):
        blade = _blade()
        blade.get_realms = Mock(
            return_value=_listing([_named("realm1", destroyed=True)])
        )
        module = _run(_params(), blade, check_mode=True)

        module.warn.assert_called_once_with(
            NOT_VERIFIED.format(
                "realms realm1 and sso/oidc/idps okta", "realm realm1 is destroyed."
            )
        )
        module.exit_json.assert_called_once_with(changed=True)
        module.fail_json.assert_not_called()
        _nothing_sent(blade)

    def test_resource_that_belongs_to_a_realm(self):
        params = _params(resource_type="dns", resource_name="realm1::dns1")
        blade, module = _check(params, {"realms": ["realm1"], "dns": ["realm1::dns1"]})

        module.warn.assert_called_once_with(
            NOT_VERIFIED.format(
                "realms realm1 and dns realm1::dns1",
                "dns realm1::dns1 belongs to a realm, and the array is only"
                " known to share array-level resources.",
            )
        )
        module.exit_json.assert_called_once_with(changed=True)
        module.fail_json.assert_not_called()

    def test_realm_read_the_array_refuses(self):
        blade, module = _check(
            _params(),
            {"realms": ["realm1"], OIDC: ["okta"]},
            get_realms=_error(ERR_NOT_PERMITTED),
        )

        # the resource is still looked up
        blade.get_sso_oidc_idps.assert_called_once_with(names=["okta"])
        module.warn.assert_called_once_with(
            NOT_VERIFIED.format(
                "realms realm1 and sso/oidc/idps okta",
                "the read of realms realm1 failed. Error: " + ERR_NOT_PERMITTED,
            )
        )
        module.exit_json.assert_called_once_with(changed=True)
        module.fail_json.assert_not_called()
        _nothing_sent(blade)

    def test_resource_read_the_array_refuses(self):
        blade, module = _check(
            _params(),
            {"realms": ["realm1"], OIDC: ["okta"]},
            get_sso_oidc_idps=_error(ERR_RESTARTING, status_code=503),
        )

        module.warn.assert_called_once_with(
            NOT_VERIFIED.format(
                "realms realm1 and sso/oidc/idps okta",
                "the read of sso/oidc/idps okta failed. Error: " + ERR_RESTARTING,
            )
        )
        module.exit_json.assert_called_once_with(changed=True)
        module.fail_json.assert_not_called()

    def test_read_that_returns_nothing(self):
        blade, module = _check(
            _params(resource_type="dns", resource_name="dns1"),
            {"realms": ["realm1"]},
            get_dns=_listing([]),
        )

        module.warn.assert_called_once_with(
            NOT_VERIFIED.format(
                "realms realm1 and dns dns1", "the array returned no dns dns1."
            )
        )
        module.exit_json.assert_called_once_with(changed=True)
        module.fail_json.assert_not_called()

    def test_resource_name_that_is_read_as_a_pattern(self):
        # the array reads a * in the name of a SAML2 identity provider as a
        # pattern and answers with the providers it matches: none of them is
        # the provider asked for
        params = _params(resource_type=SAML, resource_name="Saml*")
        blade, module = _check(
            params,
            {"realms": ["realm1"]},
            get_sso_saml2_idps=_listing([_named("Saml1")]),
        )

        blade.get_sso_saml2_idps.assert_called_once_with(names=["Saml*"])
        module.warn.assert_called_once_with(
            NOT_VERIFIED.format(
                "realms realm1 and sso/saml2/idps Saml*",
                "the array returned no sso/saml2/idps Saml*.",
            )
        )
        module.exit_json.assert_called_once_with(changed=True)
        module.fail_json.assert_not_called()
        _nothing_sent(blade)

    def test_error_without_a_full_stop_still_ends_the_sentence(self):
        blade, module = _check(
            _params(),
            {"realms": ["realm1"], OIDC: ["okta"]},
            get_realms=_error("Internal error"),
        )

        module.warn.assert_called_once_with(
            NOT_VERIFIED.format(
                "realms realm1 and sso/oidc/idps okta",
                "the read of realms realm1 failed. Error: Internal error.",
            )
        )


class TestResourceAccessCheckModeReads:
    """The realm and the resource are read only to predict a new share"""

    def test_existing_share_is_unchanged_without_the_reads(self):
        blade = _blade(accesses=[_access(ACCESS_ID, "okta")], held={})
        module = _run(_params(), blade, check_mode=True)

        blade.get_realms.assert_not_called()
        blade.get_sso_oidc_idps.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.fail_json.assert_not_called()

    def test_revoke_in_check_mode_makes_no_reads(self):
        blade = _blade(accesses=[_access(ACCESS_ID, "okta")], held={})
        module = _run(_params(state="absent"), blade, check_mode=True)

        blade.get_realms.assert_not_called()
        blade.get_sso_oidc_idps.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        module.warn.assert_not_called()

    def test_real_share_is_sent_without_the_reads(self):
        # outside check mode the array is asked and its answer is reported
        blade = _blade(held={}, post=_error(ERR_NO_IDP))
        module = _run(_params(), blade)

        blade.get_realms.assert_not_called()
        blade.get_sso_oidc_idps.assert_not_called()
        blade.post_resource_accesses_batch.assert_called_once()
        module.fail_json.assert_called_once_with(
            msg="Create resource access between realms realm1 and sso/oidc/idps"
            " okta failed. Error: " + ERR_NO_IDP
        )
        module.warn.assert_not_called()

    def test_with_realm_prefix_hint(self):
        hint = resource_access._with_realm_prefix_hint
        qualified = _module(_params(resource_name="realm1::okta"))
        assert (
            hint(qualified, "It failed")
            == "It failed. " + resource_access.REALM_PREFIX_HINT
        )
        assert (
            hint(qualified, "It failed.")
            == "It failed. " + resource_access.REALM_PREFIX_HINT
        )
        assert hint(_module(_params()), "It failed") == "It failed"


ONE_NAME = (
    "{0} must be the name of one {1}: in {2} the array reads a comma as a"
    " separator of names."
)
EVERY_MODE = [
    ("present", False),
    ("present", True),
    ("absent", False),
    ("absent", True),
]
# A resource access that is to exist, in a real run and in check mode
TO_EXIST = [("present", False), ("present", True)]


def _not_contacted(blade, connect):
    connect.assert_not_called()
    blade.get_resource_accesses.assert_not_called()
    for method, _missing in NAME_READS.values():
        getattr(blade, method).assert_not_called()
    _nothing_sent(blade)


# The warnings the collection gives for a removal under a value that cannot
# be the name of one object
NO_NAME = (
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


def _no_name_warning(params):
    """The warning of a revoke for the first name of the task that no object
    has, or None: the scope name before the resource name, types never"""
    for option in ("scope_name", "resource_name"):
        value = params[option]
        if not value.strip():
            return EMPTY_NAME.format(option, value)
        if "," in value or "*" in value:
            return NO_NAME.format(option, value)
        if re.search(r"[\x00-\x1f\x7f]", value.strip()):
            return CONTROL_NAME.format(option, value)
    return None


def _warned(module, params):
    """One warning for a name no object has, none for any other name"""
    warning = _no_name_warning(params)
    if warning is None:
        module.warn.assert_not_called()
    else:
        module.warn.assert_called_once_with(warning)


def _only_looked_up(blade, module, sent):
    """A revoke that found no resource access: one look-up, no change, and
    the warning for a name that is not the name of one object"""
    blade.get_resource_accesses.assert_called_once_with(filter=sent)
    for method, _missing in NAME_READS.values():
        getattr(blade, method).assert_not_called()
    _nothing_sent(blade)
    module.exit_json.assert_called_once_with(changed=False)
    module.fail_json.assert_not_called()
    _warned(module, module.params)
    assert module.warn.call_count == 1


class TestResourceAccessOneName:
    """A new resource access under a name with a comma is refused

    The array reads a comma as a separator of names: a read of name1,name2
    answers with the objects name1 and name2, so such a name is not the
    name of one realm or of one resource that is shared with a realm. It is
    refused before the array is contacted when the resource access is to
    exist. No resource access is held under such a name, so a revoke finds
    none and reports no change.
    """

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("resource_type", [row[0] for row in SHAREABLE])
    def test_revoke_under_a_resource_name_with_a_comma(self, resource_type, check_mode):
        params = _params(
            resource_type=resource_type, resource_name="name1,name2", state="absent"
        )
        # the array holds both names and a resource access of each
        blade = _blade(
            accesses=[
                _access(ACCESS_ID, "name1", resource_type=resource_type),
                _access(ACCESS_ID_2, "name2", resource_type=resource_type),
            ],
            held={"realms": ["realm1"], resource_type: ["name1", "name2"]},
        )
        module = _run(params, blade, check_mode=check_mode)

        _only_looked_up(blade, module, _filter(resource_type, "realm1"))

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("resource_type", ["dns", "telemetry-targets"])
    def test_revoke_under_a_realm_name_with_a_comma(self, resource_type, check_mode):
        params = _params(
            resource_type=resource_type,
            resource_name="name1",
            scope_name="realm1,realm2",
            state="absent",
        )
        # both realms hold a resource access of the resource, and the array
        # answers the look-up with both, whatever it makes of the comma
        blade = _blade(
            accesses=[
                _access(ACCESS_ID, "name1", resource_type=resource_type),
                _access(
                    ACCESS_ID_2,
                    "name1",
                    resource_type=resource_type,
                    scope_name="realm2",
                ),
            ],
            held={"realms": ["realm1", "realm2"], "dns": ["name1"]},
        )
        module = _run(params, blade, check_mode=check_mode)

        _only_looked_up(blade, module, _filter(resource_type, "realm1,realm2"))

    @pytest.mark.parametrize("state, check_mode", TO_EXIST)
    @pytest.mark.parametrize("resource_type", [row[0] for row in SHAREABLE])
    def test_resource_name_with_a_comma(self, resource_type, state, check_mode):
        params = _params(
            resource_type=resource_type, resource_name="name1,name2", state=state
        )
        # the array holds both names and a resource access of the first one
        blade = _blade(
            accesses=[_access(ACCESS_ID, "name1", resource_type=resource_type)],
            held={"realms": ["realm1"], resource_type: ["name1", "name2"]},
        )
        connect = Mock()
        module = _run(params, blade, check_mode=check_mode, connect=connect)

        module.fail_json.assert_called_once_with(
            msg=ONE_NAME.format(
                "resource_name",
                "resource of type " + resource_type,
                "name1,name2",
            )
        )
        module.exit_json.assert_not_called()
        module.warn.assert_not_called()
        _not_contacted(blade, connect)

    @pytest.mark.parametrize("state, check_mode", TO_EXIST)
    @pytest.mark.parametrize("resource_type", ["dns", "telemetry-targets"])
    def test_realm_name_with_a_comma(self, resource_type, state, check_mode):
        params = _params(
            resource_type=resource_type,
            resource_name="name1",
            scope_name="realm1,realm2",
            state=state,
        )
        blade = _blade(
            accesses=[_access(ACCESS_ID, "name1", resource_type=resource_type)],
            held={"realms": ["realm1", "realm2"], "dns": ["name1"]},
        )
        connect = Mock()
        module = _run(params, blade, check_mode=check_mode, connect=connect)

        module.fail_json.assert_called_once_with(
            msg=ONE_NAME.format("scope_name", "realm", "realm1,realm2")
        )
        module.exit_json.assert_not_called()
        module.warn.assert_not_called()
        _not_contacted(blade, connect)

    def test_the_realm_name_is_reported_first(self):
        params = _params(
            resource_type="subnets",
            resource_name="name1,name2",
            scope_name="realm1,realm2",
        )
        blade = _blade()
        connect = Mock()
        module = _run(params, blade, connect=connect)

        module.fail_json.assert_called_once_with(
            msg=ONE_NAME.format("scope_name", "realm", "realm1,realm2")
        )
        _not_contacted(blade, connect)

    def test_realm_qualified_name_with_a_comma(self):
        params = _params(resource_type="dns", resource_name="realm1::dns1,dns2")
        blade = _blade()
        connect = Mock()
        module = _run(params, blade, check_mode=True, connect=connect)

        module.fail_json.assert_called_once_with(
            msg=ONE_NAME.format(
                "resource_name", "resource of type dns", "realm1::dns1,dns2"
            )
        )
        _not_contacted(blade, connect)

    def test_resource_type_the_module_does_not_read_is_left_to_the_array(self):
        params = _params(resource_type="telemetry-targets", resource_name="tt1,tt2")
        blade = _blade(post=_error(ERR_BAD_TYPE))
        connect = Mock()
        module = _run(params, blade, connect=connect)

        connect.assert_called_once()
        blade.post_resource_accesses_batch.assert_called_once_with(
            items=[
                {
                    "resource": {
                        "name": "tt1,tt2",
                        "resource_type": "telemetry-targets",
                    },
                    "scope": {"name": "realm1", "resource_type": "realms"},
                }
            ]
        )
        module.fail_json.assert_called_once_with(
            msg="Create resource access between realms realm1 and"
            " telemetry-targets tt1,tt2 failed. Error: " + ERR_BAD_TYPE
        )

    def test_scope_type_the_module_does_not_read_is_left_to_the_array(self):
        params = _params(scope_type="other-scope", scope_name="scope1,scope2")
        blade = _blade()
        connect = Mock()
        module = _run(params, blade, connect=connect)

        connect.assert_called_once()
        blade.post_resource_accesses_batch.assert_called_once()
        module.exit_json.assert_called_once_with(changed=True)
        module.fail_json.assert_not_called()

    @pytest.mark.parametrize("state, check_mode", EVERY_MODE)
    def test_names_without_a_comma_reach_the_array(self, state, check_mode):
        params = _params(resource_type="subnets", resource_name="Data-Net", state=state)
        blade = _blade(
            accesses=[_access(ACCESS_ID, "Data-Net", resource_type="subnets")],
            held={"realms": ["realm1"], "subnets": ["Data-Net"]},
        )
        connect = Mock()
        module = _run(params, blade, check_mode=check_mode, connect=connect)

        connect.assert_called_once()
        blade.get_resource_accesses.assert_called_once_with(
            filter=_filter("subnets", "realm1")
        )
        module.exit_json.assert_called_once_with(changed=state == "absent")
        module.fail_json.assert_not_called()


class TestResourceAccessSubnetShare:
    """A subnet is shared under the name as the array holds it

    Purity//FB 4.8 holds a subnet under the spelling it was created with,
    reads it whatever the case, lists its resource access under the stored
    spelling and answers a share under another case "Subnet does not exist."
    """

    def test_share_under_the_stored_spelling(self):
        blade = _blade(held={"realms": ["realm1"], "subnets": ["Data-Net"]})
        params = _params(resource_type="subnets", resource_name="Data-Net")
        module = _run(params, blade)

        blade.post_resource_accesses_batch.assert_called_once_with(
            items=[
                {
                    "resource": {"name": "Data-Net", "resource_type": "subnets"},
                    "scope": {"name": "realm1", "resource_type": "realms"},
                }
            ]
        )
        module.exit_json.assert_called_once_with(changed=True)
        module.fail_json.assert_not_called()

    def test_share_under_the_stored_spelling_check_mode(self):
        params = _params(resource_type="subnets", resource_name="Data-Net")
        blade, module = _check(params, {"realms": ["realm1"], "subnets": ["Data-Net"]})

        module.exit_json.assert_called_once_with(changed=True)
        module.warn.assert_not_called()
        module.fail_json.assert_not_called()
        _nothing_sent(blade)

    def test_share_under_another_case_fails_in_both_modes(self):
        held = {"realms": ["realm1"], "subnets": ["Data-Net"]}
        params = _params(resource_type="subnets", resource_name="data-net")
        blade = _blade(held=held, post=_error("Subnet does not exist."))
        real = _run(params, blade)

        blade.post_resource_accesses_batch.assert_called_once()
        real.fail_json.assert_called_once_with(
            msg="Create resource access between realms realm1 and subnets"
            " data-net failed. Error: Subnet does not exist."
        )
        real.exit_json.assert_not_called()

        blade, check = _check(params, held)
        check.fail_json.assert_called_once()
        check.exit_json.assert_not_called()
        check.warn.assert_not_called()
        _nothing_sent(blade)

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_existing_share_is_found_under_another_case(self, check_mode):
        blade = _blade(
            accesses=[_access(ACCESS_ID, "Data-Net", resource_type="subnets")],
            held={"realms": ["realm1"], "subnets": ["Data-Net"]},
        )
        params = _params(resource_type="subnets", resource_name="data-net")
        module = _run(params, blade, check_mode=check_mode)

        blade.get_subnets.assert_not_called()
        blade.post_resource_accesses_batch.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.fail_json.assert_not_called()


class TestResourceAccessDocumentation:
    """What the module says about the resources that are shared with a realm"""

    @pytest.mark.parametrize("resource_type", ["subnets", "dns", "targets", OIDC, SAML])
    def test_shareable_resource_type_is_documented(self, resource_type):
        assert "C({0})".format(resource_type) in resource_access.DOCUMENTATION
        assert "resource_type: " + resource_type in resource_access.EXAMPLES
        assert resource_type in resource_access.REALM_SHAREABLE

    def test_no_example_shares_the_management_dns_configuration(self):
        assert "resource_name: management" not in resource_access.EXAMPLES

    def test_a_shared_dns_configuration_can_be_changed_from_the_realm(self):
        text = " ".join(resource_access.DOCUMENTATION.split())
        assert "A shared DNS configuration can also be changed from the realm" in text
        assert "shared with several realms can be changed" in text

    def test_a_subnet_is_named_as_the_array_holds_it(self):
        text = " ".join(resource_access.DOCUMENTATION.split())
        assert "does not find a realm, a subnet, a DNS configuration" in text
        assert "a subnet named in another case" not in text
        assert "subnets" in resource_access.EXACT_NAME_ON_CREATE

    def test_a_name_with_a_comma_is_documented_as_refused(self):
        text = " ".join(resource_access.DOCUMENTATION.split())
        assert "a name with a comma, which the array reads as a separator" in text
        assert "A realm name with a comma, which the array reads" in text
        assert "as for a name with a comma in it" not in text

    def test_a_realm_name_with_a_pattern_is_documented_as_refused(self):
        text = " ".join(resource_access.DOCUMENTATION.split())
        assert "a realm name with a C(*), which the array reads as a pattern" in text
        assert "refused whatever the letter case of I(scope_type)" in text

    def test_a_revoke_under_such_a_name_is_documented_as_no_change(self):
        text = " ".join(resource_access.DOCUMENTATION.split())
        assert (
            "of names, is refused with I(state=present). With I(state=absent)" in text
        )
        assert "These names are refused with I(state=present)." in text
        assert "the task reports no change and revokes nothing" in text


ERR_SYNTAX = "Syntax error in query."
ERR_NO_REALM = "Realm does not exist."
# A realm name that ends the quoted text of a filter and adds a term to it
WIDENING = "realm2' or scope.name='realm1"
ERR_INVALID_VALUE = "{0} is an invalid value for the specified attribute."
FILTER_TERM = r"(resource\.resource_type|scope\.name|scope\.resource_type)='([^']*)'"
FILTER_TEXT = re.compile("^{0}( (and|or) {0})*$".format(FILTER_TERM))
FILTER_PART = re.compile("(?:^| (and|or) ){0}".format(FILTER_TERM))
ERR_PATTERN_IN_A_LIST = (
    "Operator CONTAINS/LIKE can only be applied to string attributes"
)
# ("value1","value2"): a value the array reads as a list of values
VALUE_LIST = re.compile(r'^\(\s*"[^"]*"(\s*,\s*"[^"]*")*\s*\)$')
IN_PARENTHESES = re.compile(r"^\([^()]*\)$")
DNS_OF_REALMS = "resource.resource_type='dns' and scope.resource_type='realms'"


def _value_matches(held, value):
    """Compare what a resource access holds with the value of a filter term

    As a Purity//FB 4.8 array does: whatever the case, a * stands for any
    text, and a value in parentheses is a list of double-quoted values.
    """
    if VALUE_LIST.match(value):
        values = re.findall(r'"([^"]*)"', value)
        return held.lower() in [entry.lower() for entry in values]
    pattern = ".*".join(re.escape(part) for part in value.lower().split("*"))
    return bool(re.fullmatch(pattern, held.lower()))


def _served(accesses):
    """The read of the resource accesses as a Purity//FB 4.8 array serves it

    A filter is a list of terms joined with and, and of such lists joined
    with or. A value is quoted and compared as _value_matches says. Text
    that does not read as such a filter, as the text after a quote inside a
    value, is answered with an error response, and so are a value in
    parentheses that is not a list of double-quoted values and a list with
    a * in it.
    """

    def text(access, attribute):
        for part in attribute.split("."):
            access = getattr(access, part)
        return access

    def read(**kwargs):
        if "filter" not in kwargs:
            return _listing(list(accesses))
        if not FILTER_TEXT.match(kwargs["filter"]):
            return _error(ERR_SYNTAX)
        groups = [[]]
        for joined, key, value in FILTER_PART.findall(kwargs["filter"]):
            if VALUE_LIST.match(value) and "*" in value:
                return _error(ERR_PATTERN_IN_A_LIST)
            if IN_PARENTHESES.match(value) and not VALUE_LIST.match(value):
                return _error(ERR_INVALID_VALUE.format(value))
            if joined == "or":
                groups.append([])
            groups[-1].append((key, value))
        found = [
            access
            for access in accesses
            if any(
                all(_value_matches(text(access, key), value) for key, value in group)
                for group in groups
            )
        ]
        return _listing(found)

    return Mock(side_effect=read)


def _dns_params(**overrides):
    params = _params(resource_type="dns", resource_name="dns1")
    params.update(overrides)
    return params


def _dns_blade(accesses=None, post=None):
    """An array that holds realm1, realm2 and the DNS configuration dns1"""
    blade = _blade(post=post, held={"realms": ["realm1", "realm2"], "dns": ["dns1"]})
    blade.get_resource_accesses = _served(accesses or [])
    return blade


def _dns_share(access_id=ACCESS_ID, scope_name="realm1"):
    return _access(access_id, "dns1", resource_type="dns", scope_name=scope_name)


class TestResourceAccessQuoteInAValue:
    """A value with a single quote does not reach the filter of the look-up

    The filter quotes each value and Purity//FB 4.8 has no escape for a
    quote inside one. It answers "Syntax error in query." to a value such as
    it's, and it reads the text after the quote as part of the query, so a
    value can add a term that selects the resource accesses of another
    realm.
    """

    def test_what_the_array_does_with_a_quote_in_the_filter(self):
        blade = _dns_blade(accesses=[_dns_share()])

        broken = blade.get_resource_accesses(filter=_filter("dns", "it's"))
        assert broken.status_code == 400
        widened = blade.get_resource_accesses(filter=_filter("dns", WIDENING))
        assert [item.scope.name for item in widened.items] == ["realm1"]
        other = blade.get_resource_accesses(filter=_filter("dns", "realm2"))
        assert other.total_item_count == 0

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_revoke_leaves_the_share_of_another_realm_alone(self, check_mode):
        blade = _dns_blade(accesses=[_dns_share()])
        params = _dns_params(scope_name=WIDENING, state="absent")
        module = _run(params, blade, check_mode=check_mode)

        blade.get_resource_accesses.assert_called_once_with(filter=DNS_OF_REALMS)
        blade.delete_resource_accesses.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.fail_json.assert_not_called()

    def test_share_of_another_realm_is_not_taken_for_the_one_asked_for(self):
        blade = _dns_blade(accesses=[_dns_share()], post=_error(ERR_NO_REALM))
        module = _run(_dns_params(scope_name=WIDENING), blade)

        blade.post_resource_accesses_batch.assert_called_once_with(
            items=[
                {
                    "resource": {"name": "dns1", "resource_type": "dns"},
                    "scope": {"name": WIDENING, "resource_type": "realms"},
                }
            ]
        )
        module.fail_json.assert_called_once_with(
            msg="Create resource access between realms {0} and dns dns1 failed."
            " Error: {1}".format(WIDENING, ERR_NO_REALM)
        )
        module.exit_json.assert_not_called()

    def test_share_of_another_realm_is_not_taken_in_check_mode(self):
        blade = _dns_blade(accesses=[_dns_share()])
        module = _run(_dns_params(scope_name=WIDENING), blade, check_mode=True)

        module.fail_json.assert_called_once_with(
            msg=WOULD_FAIL.format(
                "realms {0} and dns dns1".format(WIDENING), "Error: " + ERR_NO_REALM
            )
        )
        module.exit_json.assert_not_called()
        _nothing_sent(blade)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "option, value, sent",
        [
            ("scope_name", "it's", DNS_OF_REALMS),
            (
                "resource_type",
                "d'ns",
                "scope.name='realm1' and scope.resource_type='realms'",
            ),
            (
                "scope_type",
                "real'ms",
                "resource.resource_type='dns' and scope.name='realm1'",
            ),
        ],
    )
    def test_revoke_is_unchanged_instead_of_a_syntax_error(
        self, option, value, sent, check_mode
    ):
        # the terms that are left select the share of realm1, which is not
        # the resource access the task names
        blade = _dns_blade(accesses=[_dns_share()])
        params = _dns_params(state="absent", **{option: value})
        module = _run(params, blade, check_mode=check_mode)

        blade.get_resource_accesses.assert_called_once_with(filter=sent)
        blade.delete_resource_accesses.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.fail_json.assert_not_called()

    def test_no_filter_when_every_value_holds_a_quote(self):
        blade = _dns_blade(accesses=[_dns_share()])
        params = _dns_params(
            resource_type="d'ns", scope_type="real'ms", scope_name="it's"
        )
        params["state"] = "absent"
        module = _run(params, blade)

        blade.get_resource_accesses.assert_called_once_with()
        blade.delete_resource_accesses.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.fail_json.assert_not_called()

    def test_share_check_mode_fails_as_the_create_would(self):
        blade = _dns_blade(accesses=[_dns_share()])
        module = _run(_dns_params(scope_name="it's"), blade, check_mode=True)

        blade.get_realms.assert_called_once_with(names=["it's"])
        module.fail_json.assert_called_once_with(
            msg=WOULD_FAIL.format("realms it's and dns dns1", "Error: " + ERR_NO_REALM)
        )
        module.exit_json.assert_not_called()
        _nothing_sent(blade)

    def test_share_is_sent_and_the_array_decides(self):
        blade = _dns_blade(accesses=[_dns_share()], post=_error(ERR_NO_REALM))
        module = _run(_dns_params(scope_name="it's"), blade)

        blade.get_resource_accesses.assert_called_once_with(filter=DNS_OF_REALMS)
        blade.post_resource_accesses_batch.assert_called_once()
        module.fail_json.assert_called_once_with(
            msg="Create resource access between realms it's and dns dns1 failed."
            " Error: " + ERR_NO_REALM
        )
        module.exit_json.assert_not_called()

    def test_share_of_a_resource_type_with_a_quote_check_mode(self):
        blade = _dns_blade(accesses=[_dns_share()])
        module = _run(_dns_params(resource_type="d'ns"), blade, check_mode=True)

        module.fail_json.assert_not_called()
        module.warn.assert_called_once()
        assert "can only check a resource of type" in module.warn.call_args[0][0]
        module.exit_json.assert_called_once_with(changed=True)
        _nothing_sent(blade)

    def test_a_value_with_a_quote_is_compared_whatever_its_case(self):
        # the scope types are defined by the array: one whose names can hold
        # a quote is found by the comparison in the module
        held = _access(ACCESS_ID, "okta")
        held.scope = _reference("o'brien", "other-scope", REALM_ID)
        other = _access(ACCESS_ID_2, "okta")
        other.scope = _reference("obrien", "other-scope", REALM_ID)
        blade = _dns_blade(accesses=[other, held])

        params = _params(scope_type="other-scope", scope_name="O'Brien")
        assert get_resource_access(_module(params), blade) == (True, ACCESS_ID)
        blade.get_resource_accesses.assert_called_once_with(
            filter="resource.resource_type='sso/oidc/idps'"
            " and scope.resource_type='other-scope'"
        )
        params = _params(scope_type="other-scope", scope_name="o'bri")
        assert get_resource_access(_module(params), blade) == (False, False)

    @pytest.mark.parametrize("scope_name", ["realm1", "REALM1", 'realm"1', "realm\\1"])
    def test_a_value_without_a_quote_stays_in_the_filter(self, scope_name):
        blade = _dns_blade(accesses=[_dns_share()])

        get_resource_access(_module(_dns_params(scope_name=scope_name)), blade)

        blade.get_resource_accesses.assert_called_once_with(
            filter=_filter("dns", scope_name)
        )

    def test_a_read_the_array_refuses_still_fails_the_revoke(self):
        blade = _dns_blade()
        blade.get_resource_accesses = Mock(return_value=_error(ERR_NOT_PERMITTED))
        module = _run(_dns_params(scope_name="it's", state="absent"), blade)

        module.fail_json.assert_called_once_with(
            msg="Get resource access between realms it's and dns dns1 failed."
            " Error: " + ERR_NOT_PERMITTED
        )
        module.exit_json.assert_not_called()
        blade.delete_resource_accesses.assert_not_called()

    def test_attribute_text(self):
        access = _dns_share(scope_name="Realm1")

        assert resource_access._attribute_text(access, "scope.name") == "realm1"
        assert resource_access._attribute_text(access, "resource.resource_type") == (
            "dns"
        )
        # an attribute the array did not return compares with no value
        assert resource_access._attribute_text(access, "scope.realm.name") == ""
        access.scope = None
        assert resource_access._attribute_text(access, "scope.name") == ""


ONE_REALM = (
    "scope_name must be the name of one realm: in {0} the array reads * as a"
    " pattern."
)
ERR_NO_DNS = "DNS does not exist."
ERR_NOT_A_TYPE = (
    "Cannot deserialize value of type `ResourceType` from String: not one of"
    " the values accepted for Enum class"
)
# Values without a single quote that the filter does not read as one value,
# each with the option that holds it. The array holds the DNS configuration
# dns1 and its shares with realm1 and realm2.
NOT_ONE_VALUE = [
    {"scope_name": '("realm1")'},
    {"scope_name": '("realm9","realm1")', "scope_type": "Realms"},
    {"scope_name": "realm*", "scope_type": "realm*"},
    {"scope_name": "*", "scope_type": "*"},
    {"resource_type": "d*"},
    {"resource_type": "*"},
    {"resource_type": '("subnets","dns")'},
    {"scope_type": "realm*"},
    {"scope_type": "*"},
    {"scope_type": '("other-scope","realms")'},
    {"resource_type": "*", "scope_type": "*", "scope_name": '("realm1")'},
]


def _both_shares():
    return [_dns_share(), _dns_share(ACCESS_ID_2, "realm2")]


def _scopes(response):
    return sorted(item.scope.name for item in response.items)


def _as_sent_before(params):
    """The filter of the look-up for values without a single quote"""
    return (
        "resource.resource_type='{resource_type}' and scope.name='{scope_name}'"
        " and scope.resource_type='{scope_type}'".format(**params)
    )


def _as_sent_to_revoke(params):
    """The filter of the look-up of a revoke: without the values that hold
    a quote, a parenthesis or a control character"""
    terms = [
        "{0}='{1}'".format(attribute, params[option])
        for attribute, option in (
            ("resource.resource_type", "resource_type"),
            ("scope.name", "scope_name"),
            ("scope.resource_type", "scope_type"),
        )
        if not re.search(r"['()\x00-\x1f\x7f]", params[option])
    ]
    return {"filter": " and ".join(terms)} if terms else {}


class TestResourceAccessOnlyTheOneOfTheTask:
    """The look-up returns the resource access the task names and no other

    Purity//FB 4.8 reads a * in a value of the filter as a pattern and a
    value such as ("realm2","realm1") as a list of values, so the answer to
    the look-up can hold the resource accesses of other realms, or of other
    types, than the ones of the task. A new resource access under a realm
    name with a * is refused before the array is contacted; a revoke under
    it, and any other such value, selects nothing.
    """

    def test_what_the_array_does_with_a_pattern_and_a_list(self):
        read = _dns_blade(accesses=_both_shares()).get_resource_accesses

        assert _scopes(read(filter=_filter("dns", "realm*"))) == ["realm1", "realm2"]
        assert _scopes(read(filter=_filter("d*", "REALM2"))) == ["realm2"]
        assert _scopes(read(filter=_filter("dns", '("realm1")'))) == ["realm1"]
        listed = read(filter=_filter("dns", '("realm9", "REALM2")'))
        assert _scopes(listed) == ["realm2"]
        # nothing else in a value is read as more than the text it is
        for literal in ("realm?", "realm[12]", "realm1,realm2", "realm9 or realm1"):
            assert read(filter=_filter("dns", literal)).total_item_count == 0
        invalid = read(filter=_filter("dns", "(realm1)"))
        assert invalid.status_code == 400
        assert invalid.errors[0].message == ERR_INVALID_VALUE.format("(realm1)")
        invalid = read(filter=_filter("dns", '("realm*")'))
        assert invalid.status_code == 400
        assert invalid.errors[0].message == ERR_PATTERN_IN_A_LIST

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("scope_type", ["realms", "Realms", "REALMS"])
    @pytest.mark.parametrize("scope_name", ["realm*", "*", "re*1", "realm1*"])
    def test_revoke_under_a_realm_name_with_a_pattern_revokes_nothing(
        self, scope_name, scope_type, check_mode
    ):
        # no realm name holds a *, so no resource access is held under it:
        # the shares of the realms the pattern matches are not the task's
        blade = _dns_blade(accesses=_both_shares())
        params = _dns_params(
            scope_type=scope_type, scope_name=scope_name, state="absent"
        )
        module = _run(params, blade, check_mode=check_mode)

        sent = _as_sent_before(params)
        answer = blade.get_resource_accesses.side_effect(filter=sent)
        assert answer.total_item_count > 0
        _only_looked_up(blade, module, sent)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "values",
        [
            {"scope_name": "realm*"},
            {"scope_name": "*", "scope_type": "Realms"},
            {"scope_name": "realm1,realm2"},
            {"resource_name": "dns1,dns2"},
            {"resource_name": "dns1,dns2", "scope_name": "realm1,realm*"},
        ],
    )
    def test_revoke_under_such_a_name_whatever_the_array_answers(
        self, values, check_mode
    ):
        # an array that answers the look-up with every resource access it
        # holds: none of them has the names of the task
        blade = _blade(
            accesses=_both_shares(), held={"realms": ["realm1"], "dns": ["dns1"]}
        )
        params = _dns_params(state="absent", **values)
        module = _run(params, blade, check_mode=check_mode)

        _only_looked_up(blade, module, _as_sent_before(params))

    @pytest.mark.parametrize("state, check_mode", TO_EXIST)
    @pytest.mark.parametrize("scope_name", ["realm*", "*", "re*1", "realm1*"])
    def test_realm_name_with_a_pattern_is_refused(self, scope_name, state, check_mode):
        blade = _dns_blade(accesses=_both_shares())
        connect = Mock()
        params = _dns_params(scope_name=scope_name, state=state)
        module = _run(params, blade, check_mode=check_mode, connect=connect)

        module.fail_json.assert_called_once_with(msg=ONE_REALM.format(scope_name))
        module.exit_json.assert_not_called()
        module.warn.assert_not_called()
        _not_contacted(blade, connect)

    def test_a_comma_is_reported_before_a_pattern(self):
        blade = _dns_blade(accesses=_both_shares())
        connect = Mock()
        module = _run(_dns_params(scope_name="realm1,realm*"), blade, connect=connect)

        module.fail_json.assert_called_once_with(
            msg=ONE_NAME.format("scope_name", "realm", "realm1,realm*")
        )
        _not_contacted(blade, connect)

    @pytest.mark.parametrize("state, check_mode", TO_EXIST)
    @pytest.mark.parametrize("scope_type", ["Realms", "REALMS", "rEaLmS"])
    @pytest.mark.parametrize("scope_name", ["realm*", "*"])
    def test_pattern_is_refused_whatever_the_case_of_the_scope_type(
        self, scope_name, scope_type, state, check_mode
    ):
        # the look-up finds a realm scope under any letter case of its type,
        # so a pattern for its name is no more the name of one realm there
        blade = _dns_blade(accesses=_both_shares())
        connect = Mock()
        params = _dns_params(scope_type=scope_type, scope_name=scope_name, state=state)
        module = _run(params, blade, check_mode=check_mode, connect=connect)

        module.fail_json.assert_called_once_with(msg=ONE_REALM.format(scope_name))
        module.exit_json.assert_not_called()
        module.warn.assert_not_called()
        _not_contacted(blade, connect)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("scope_type", ["realm", " realms", "realms ", "realm*"])
    def test_pattern_under_a_scope_type_that_is_not_realms_reaches_the_array(
        self, scope_type, check_mode
    ):
        blade = _dns_blade(accesses=_both_shares())
        params = _dns_params(scope_type=scope_type, scope_name="realm*", state="absent")
        module = _run(params, blade, check_mode=check_mode)

        blade.get_resource_accesses.assert_called_once_with(
            filter=_as_sent_before(params)
        )
        blade.delete_resource_accesses.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.fail_json.assert_not_called()

    @pytest.mark.parametrize("state, check_mode", EVERY_MODE)
    def test_comma_under_another_case_of_the_scope_type_reaches_the_array(
        self, state, check_mode
    ):
        # the array takes a comma in a value of the filter as it is, so no
        # resource access is found; the create is left to the array, which
        # knows the scope type only as realms
        blade = _dns_blade(accesses=_both_shares(), post=_error(ERR_NOT_A_TYPE))
        params = _dns_params(
            scope_type="Realms", scope_name="realm1,realm2", state=state
        )
        module = _run(params, blade, check_mode=check_mode)

        blade.get_resource_accesses.assert_called_once_with(
            filter=_as_sent_before(params)
        )
        blade.delete_resource_accesses.assert_not_called()
        if state == "absent":
            module.exit_json.assert_called_once_with(changed=False)
            module.fail_json.assert_not_called()
        elif check_mode:
            module.exit_json.assert_called_once_with(changed=True)
            module.warn.assert_called_once()
            blade.post_resource_accesses_batch.assert_not_called()
        else:
            blade.post_resource_accesses_batch.assert_called_once()
            module.fail_json.assert_called_once()

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("values", NOT_ONE_VALUE)
    def test_revoke_selects_nothing_for_a_pattern_or_a_list(self, values, check_mode):
        blade = _dns_blade(accesses=_both_shares())
        params = _dns_params(state="absent", **values)
        module = _run(params, blade, check_mode=check_mode)

        # a value in parentheses is left out of the filter of a revoke; the
        # array answers the look-up with the shares of realm1 and realm2 or
        # with one of them
        sent = _as_sent_to_revoke(params)
        blade.get_resource_accesses.assert_called_once_with(**sent)
        answer = blade.get_resource_accesses.side_effect(**sent)
        assert answer.total_item_count > 0
        blade.delete_resource_accesses.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.fail_json.assert_not_called()

    @pytest.mark.parametrize("values", NOT_ONE_VALUE)
    def test_share_is_not_taken_as_made_for_a_pattern_or_a_list(self, values):
        params = _dns_params(**values)
        # the array knows no such realm, or no such type
        refusal = ERR_NO_REALM if list(values) == ["scope_name"] else ERR_NOT_A_TYPE
        blade = _dns_blade(accesses=_both_shares(), post=_error(refusal))
        module = _run(params, blade)

        # the values go to the array as they are and the array decides
        blade.post_resource_accesses_batch.assert_called_once_with(
            items=[
                {
                    "resource": {
                        "name": "dns1",
                        "resource_type": params["resource_type"],
                    },
                    "scope": {
                        "name": params["scope_name"],
                        "resource_type": params["scope_type"],
                    },
                }
            ]
        )
        module.fail_json.assert_called_once_with(
            msg="Create resource access between {0} failed. Error: {1}".format(
                resource_access._access_text(module), refusal
            )
        )
        module.exit_json.assert_not_called()

    def test_share_with_a_list_for_a_realm_fails_in_check_mode_too(self):
        blade = _dns_blade(accesses=_both_shares())
        params = _dns_params(scope_name='("realm1")')
        module = _run(params, blade, check_mode=True)

        blade.get_realms.assert_called_once_with(names=['("realm1")'])
        module.fail_json.assert_called_once_with(
            msg=WOULD_FAIL.format(
                'realms ("realm1") and dns dns1', "Error: " + ERR_NO_REALM
            )
        )
        module.exit_json.assert_not_called()
        _nothing_sent(blade)

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_pattern_in_a_scope_the_module_does_not_read(self, check_mode):
        # the scope types are defined by the array: a * in the name of
        # another scope is left to the array, and selects nothing here
        held = _access(ACCESS_ID, "okta")
        held.scope = _reference("scope1", "other-scope", REALM_ID)
        blade = _dns_blade(accesses=[held])
        params = _params(scope_type="other-scope", scope_name="scope*", state="absent")
        module = _run(params, blade, check_mode=check_mode)

        blade.get_resource_accesses.assert_called_once_with(
            filter=_as_sent_before(params)
        )
        blade.delete_resource_accesses.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.fail_json.assert_not_called()

    def test_access_of_another_type_under_the_same_names_is_left_alone(self):
        subnet = _access(ACCESS_ID, "shared1", resource_type="subnets")
        blade = _dns_blade(accesses=[subnet])
        params = _dns_params(resource_name="shared1", resource_type="*", state="absent")
        module = _run(params, blade)

        blade.delete_resource_accesses.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_pattern_in_a_resource_name_is_left_to_the_array(self, check_mode):
        blade = _dns_blade(accesses=_both_shares(), post=_error(ERR_NO_DNS))
        module = _run(_dns_params(resource_name="dns*"), blade, check_mode=check_mode)

        if check_mode:
            blade.get_dns.assert_called_once_with(names=["dns*"])
            expected = WOULD_FAIL.format(
                "realms realm1 and dns dns*", "Error: " + ERR_NO_DNS
            )
            _nothing_sent(blade)
        else:
            blade.post_resource_accesses_batch.assert_called_once()
            expected = (
                "Create resource access between realms realm1 and dns dns* failed."
                " Error: " + ERR_NO_DNS
            )
        module.fail_json.assert_called_once_with(msg=expected)
        module.exit_json.assert_not_called()

    def test_revoke_with_a_pattern_in_the_resource_name_is_unchanged(self):
        blade = _dns_blade(accesses=_both_shares())
        module = _run(_dns_params(resource_name="dns*", state="absent"), blade)

        blade.delete_resource_accesses.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @pytest.mark.parametrize("state, check_mode", EVERY_MODE)
    def test_access_is_found_whatever_the_case_of_names_and_types(
        self, state, check_mode
    ):
        blade = _dns_blade(accesses=_both_shares())
        params = _dns_params(
            resource_type="DNS",
            resource_name="DNS1",
            scope_type="Realms",
            scope_name="REALM2",
            state=state,
        )
        module = _run(params, blade, check_mode=check_mode)

        blade.get_resource_accesses.assert_called_once_with(
            filter=_as_sent_before(params)
        )
        blade.post_resource_accesses_batch.assert_not_called()
        if state == "absent" and not check_mode:
            blade.delete_resource_accesses.assert_called_once_with(ids=[ACCESS_ID_2])
        else:
            blade.delete_resource_accesses.assert_not_called()
        module.exit_json.assert_called_once_with(changed=state == "absent")
        module.fail_json.assert_not_called()

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "values",
        [
            {"scope_name": "(realm1)"},
            {"scope_name": "(realm1,realm2)"},
            {"scope_name": '("realm*")'},
            {"scope_name": "(realm*)", "scope_type": "Realms"},
            {"resource_type": "(dns)"},
            {"resource_type": "(subnets,dns)"},
            {"scope_type": "(realms)"},
            {"scope_type": "(other-scope,realms)", "scope_name": "(realm1)"},
            {"resource_type": "(dns)", "scope_type": "(realms)", "scope_name": "(*)"},
            {"resource_name": "(dns1)"},
            {"scope_name": "realm1\x00"},
            {"resource_type": "dns\n"},
        ],
    )
    def test_a_value_the_filter_does_not_take_revokes_nothing(self, values, check_mode):
        # the array refuses a filter with a value in parentheses, so it is
        # left out of the filter of a revoke, and so is a value with a
        # control character: the look-up is answered and holds no resource
        # access under the values of the task
        blade = _dns_blade(accesses=_both_shares())
        params = _dns_params(state="absent", **values)
        refused = blade.get_resource_accesses.side_effect(
            filter=_as_sent_before(params)
        )
        in_the_filter = ("resource_type", "scope_name", "scope_type")
        if "(" in "".join(values.get(option, "") for option in in_the_filter):
            assert refused.status_code == 400
        module = _run(params, blade, check_mode=check_mode)

        blade.get_resource_accesses.assert_called_once_with(
            **_as_sent_to_revoke(params)
        )
        module.fail_json.assert_not_called()
        # a scope name or resource name that also holds a comma, a * or a
        # control character is warned about; parentheses alone are not
        _warned(module, params)
        module.exit_json.assert_called_once_with(changed=False)
        blade.delete_resource_accesses.assert_not_called()

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_revoke_under_names_with_parentheses_finds_the_access(self, check_mode):
        # whatever the array holds under such a name is found by the
        # comparison and revoked by its id
        held = _dns_share(ACCESS_ID_2, "realm(2)")
        blade = _dns_blade(accesses=_both_shares() + [held])
        params = _dns_params(scope_name="REALM(2)", state="absent")
        module = _run(params, blade, check_mode=check_mode)

        blade.get_resource_accesses.assert_called_once_with(filter=DNS_OF_REALMS)
        if check_mode:
            blade.delete_resource_accesses.assert_not_called()
        else:
            blade.delete_resource_accesses.assert_called_once_with(ids=[ACCESS_ID_2])
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("state, check_mode", TO_EXIST)
    @pytest.mark.parametrize("scope_name", ["(realm1)", '("realm1")'])
    def test_a_value_in_parentheses_reaches_the_filter_of_a_share(
        self, scope_name, state, check_mode
    ):
        # a resource access that is to exist is looked up as before
        blade = _dns_blade(accesses=_both_shares(), post=_error(ERR_NO_REALM))
        params = _dns_params(scope_name=scope_name, state=state)
        _run(params, blade, check_mode=check_mode)

        blade.get_resource_accesses.assert_called_once_with(
            filter=_as_sent_before(params)
        )

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_a_refused_look_up_still_fails_the_revoke(self, check_mode):
        blade = _blade_refusing_the_read(_error(ERR_NOT_PERMITTED))
        params = _params(scope_name="(realm1)", state="absent")
        module = _run(params, blade, check_mode=check_mode)

        module.fail_json.assert_called_once_with(
            msg="Get resource access between realms (realm1) and sso/oidc/idps okta"
            " failed. Error: " + ERR_NOT_PERMITTED
        )
        module.exit_json.assert_not_called()
        blade.delete_resource_accesses.assert_not_called()

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_revoke_on_an_array_without_resource_accesses_is_unchanged(
        self, check_mode
    ):
        blade = _dns_blade(accesses=_both_shares())
        params = _dns_params(state="absent")
        module = _run(params, blade, check_mode=check_mode, api_version="2.18")

        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_share_on_an_array_without_resource_accesses_still_fails(self, check_mode):
        blade = _dns_blade()
        module = _run(_dns_params(), blade, check_mode=check_mode, api_version="2.18")

        module.fail_json.assert_called_once_with(
            msg="Resource Access is not supported. Purity//FB 4.6.1, or higher, "
            "is required."
        )
        module.exit_json.assert_not_called()
        assert blade.mock_calls == []

    def test_every_value_of_the_task_is_compared(self):
        # an answer that holds more than the filter asks for, whatever the
        # reason: only the resource access of the task is returned
        accesses = [
            _access(ACCESS_ID, "dns1", resource_type="subnets"),
            _dns_share(ACCESS_ID_2, "realm2"),
        ]
        other_scope = _dns_share("10314f42-020d-7080-8013-000000000003")
        other_scope.scope = _reference("realm1", "other-scope", REALM_ID)
        accesses.append(other_scope)
        blade = _blade(accesses=accesses)

        assert get_resource_access(_module(_dns_params()), blade) == (False, False)
        accesses.append(_dns_share("10314f42-020d-7080-8013-000000000004"))
        assert get_resource_access(_module(_dns_params()), blade) == (
            True,
            "10314f42-020d-7080-8013-000000000004",
        )


# Values that cannot be the name of one object, as the collection counts them
NOT_A_NAME = [
    "name1,name2",
    "name1,",
    ",name1",
    " name1 , ",
    "name*",
    "*",
    "na*1",
    "",
    "   ",
    "name1\nname2",
    "name1\x00",
]


class TestResourceAccessRevokeUnderNoName:
    """A revoke under a name that no object has says so with one warning

    A scope name or a resource name that is empty or holds a comma, a * or
    a control character is not the name of one object. The look-up is made
    as for any other name and returns a resource access only under the
    names and types of the task, so the task finds none, reports no change
    and revokes nothing, in check mode and in a real run alike. It ends
    with the one warning the collection gives for such a name.
    """

    def test_module_runs_with_the_name_helper_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        assert (
            resource_access.absent_unless_one_object_name
            is real_common.absent_unless_one_object_name
        )

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("option", ["scope_name", "resource_name"])
    @pytest.mark.parametrize("value", NOT_A_NAME)
    def test_name_of_no_object_is_unchanged_with_one_warning(
        self, value, option, check_mode
    ):
        # the array holds the shares of dns1 with realm1 and realm2
        blade = _dns_blade(accesses=_both_shares())
        params = _dns_params(state="absent", **{option: value})
        connect = Mock()
        module = _run(params, blade, check_mode=check_mode, connect=connect)

        # the look-up is the one of any other revoke
        connect.assert_called_once()
        blade.get_resource_accesses.assert_called_once_with(
            **_as_sent_to_revoke(params)
        )
        for method, _missing in NAME_READS.values():
            getattr(blade, method).assert_not_called()
        _nothing_sent(blade)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        assert _no_name_warning(params) is not None
        module.warn.assert_called_once_with(_no_name_warning(params))

    @pytest.mark.parametrize(
        "option, value, warning",
        [
            ("scope_name", "realm1,realm2", NO_NAME),
            ("resource_name", "dns*", NO_NAME),
            ("scope_name", "  ", EMPTY_NAME),
            ("resource_name", "dns1\ndns2", CONTROL_NAME),
        ],
    )
    def test_the_warning_names_the_option_and_shows_the_value(
        self, option, value, warning
    ):
        blade = _dns_blade(accesses=_both_shares())
        params = _dns_params(state="absent", **{option: value})
        module = _run(params, blade)

        module.warn.assert_called_once_with(warning.format(option, value))
        assert repr(value) in module.warn.call_args[0][0]

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_one_warning_for_two_such_names(self, check_mode):
        blade = _dns_blade(accesses=_both_shares())
        params = _dns_params(
            state="absent", scope_name="realm*", resource_name="dns1,dns2"
        )
        module = _run(params, blade, check_mode=check_mode)

        module.warn.assert_called_once_with(NO_NAME.format("scope_name", "realm*"))
        module.exit_json.assert_called_once_with(changed=False)
        _nothing_sent(blade)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "values",
        [
            {"scope_type": "other-scope", "scope_name": "scope*"},
            {"scope_type": "Realms", "scope_name": "realm1,realm2"},
            {"resource_type": "telemetry-targets", "resource_name": "tt1,tt2"},
            {"resource_type": "telemetry-targets", "resource_name": "tt*"},
        ],
    )
    def test_warning_whatever_the_type_of_scope_and_resource(self, values, check_mode):
        # the types are defined by the array; a name is a name under each
        blade = _dns_blade(accesses=_both_shares())
        params = _dns_params(state="absent", **values)
        module = _run(params, blade, check_mode=check_mode)

        blade.get_resource_accesses.assert_called_once_with(
            filter=_as_sent_before(params)
        )
        _nothing_sent(blade)
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once_with(_no_name_warning(params))

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "values",
        [
            {"resource_type": "d*"},
            {"resource_type": "subnets,dns"},
            {"resource_type": ""},
            {"scope_type": "realm*"},
            {"scope_type": "other-scope,realms"},
            {"scope_type": " "},
        ],
    )
    def test_a_type_is_not_a_name(self, values, check_mode):
        # unchanged: a type selects nothing unless it is the type of the
        # resource access, and only names are warned about
        blade = _dns_blade(accesses=_both_shares())
        params = _dns_params(state="absent", **values)
        module = _run(params, blade, check_mode=check_mode)

        _nothing_sent(blade)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_not_called()

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "values",
        [
            {"scope_name": "realm9"},
            {"scope_name": " realm1 "},
            {"resource_name": "dns9"},
            {"resource_name": " dns1 "},
            {"resource_name": "realm1::dns1"},
            {"resource_name": "dns1\n"},
            {"scope_name": "it's"},
            {"scope_name": "(realm1)"},
            {"scope_name": '("realm1")'},
            {"scope_name": "realm?"},
        ],
    )
    def test_a_name_of_one_object_is_unchanged_without_a_warning(
        self, values, check_mode
    ):
        # unchanged: a name that is held by no resource access, and a name
        # with blanks around it, which the look-up compares as it is given
        blade = _dns_blade(accesses=_both_shares())
        params = _dns_params(state="absent", **values)
        module = _run(params, blade, check_mode=check_mode)

        blade.get_resource_accesses.assert_called_once_with(
            **_as_sent_to_revoke(params)
        )
        _nothing_sent(blade)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_not_called()

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("held_name", ["scope1,scope2", "scope*"])
    def test_access_the_array_holds_under_such_a_name_is_still_revoked(
        self, held_name, check_mode
    ):
        # unchanged: the comparison decides. Whatever the array holds under
        # exactly the names of the task is revoked by its id, and the other
        # resource accesses the look-up returns are left alone
        held = _access(ACCESS_ID_2, "okta")
        held.scope = _reference(held_name, "other-scope", REALM_ID)
        other = _access(ACCESS_ID, "okta")
        other.scope = _reference("scope1", "other-scope", REALM_ID)
        blade = _dns_blade(accesses=[other, held])
        params = _params(scope_type="other-scope", scope_name=held_name, state="absent")
        module = _run(params, blade, check_mode=check_mode)

        if check_mode:
            blade.delete_resource_accesses.assert_not_called()
        else:
            blade.delete_resource_accesses.assert_called_once_with(ids=[ACCESS_ID_2])
        module.exit_json.assert_called_once_with(changed=True)
        module.warn.assert_not_called()

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "values", [{"scope_name": "realm*"}, {"resource_name": "dns1,dns2"}]
    )
    def test_a_refused_look_up_still_fails_the_revoke(self, values, check_mode):
        # unchanged: what the array holds is not known, so the task fails
        blade = _blade_refusing_the_read(_error(ERR_NOT_PERMITTED))
        params = _dns_params(state="absent", **values)
        module = _run(params, blade, check_mode=check_mode)

        module.fail_json.assert_called_once_with(
            msg="Get resource access between {0} failed. Error: {1}".format(
                resource_access._access_text(module), ERR_NOT_PERMITTED
            )
        )
        module.exit_json.assert_not_called()
        module.warn.assert_not_called()
        _nothing_sent(blade)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "values", [{"scope_name": "realm*"}, {"resource_name": "dns1,"}]
    )
    def test_array_without_resource_accesses_gets_the_warning_too(
        self, values, check_mode
    ):
        blade = _dns_blade(accesses=_both_shares())
        params = _dns_params(state="absent", **values)
        module = _run(params, blade, check_mode=check_mode, api_version="2.18")

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once_with(_no_name_warning(params))
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "values",
        [
            {"scope_type": "Realms", "scope_name": "realm1,realm2"},
            {"scope_type": "other-scope", "scope_name": "scope*"},
            {"resource_type": "telemetry-targets", "resource_name": "tt1,tt2"},
            {"resource_name": "dns*"},
        ],
    )
    def test_only_a_revoke_is_settled_by_its_names(self, values, check_mode):
        # unchanged: a resource access that is to exist is left to the array
        # or refused by the module, and never gets the warning of a removal
        blade = _dns_blade(accesses=_both_shares(), post=_error(ERR_NO_REALM))
        params = _dns_params(**values)
        module = _run(params, blade, check_mode=check_mode)

        for call in module.warn.call_args_list:
            assert "is not the name of one object" not in call[0][0]
        for call in module.exit_json.call_args_list:
            assert call[1] == {"changed": True}
        if check_mode:
            _nothing_sent(blade)
        else:
            blade.post_resource_accesses_batch.assert_called_once()

    @pytest.mark.parametrize("state, check_mode", EVERY_MODE)
    def test_existing_access_under_plain_names_is_handled_as_before(
        self, state, check_mode
    ):
        blade = _dns_blade(accesses=_both_shares())
        module = _run(_dns_params(state=state), blade, check_mode=check_mode)

        if state == "absent" and not check_mode:
            blade.delete_resource_accesses.assert_called_once_with(ids=[ACCESS_ID])
        else:
            blade.delete_resource_accesses.assert_not_called()
        blade.post_resource_accesses_batch.assert_not_called()
        module.exit_json.assert_called_once_with(changed=state == "absent")
        module.warn.assert_not_called()

    def test_the_warning_is_documented(self):
        text = " ".join(resource_access.DOCUMENTATION.split())
        assert (
            "With I(state=absent) a I(resource_name) or I(scope_name) that is "
            "empty or holds a comma, a C(*) or a control character is not the "
            "name of one object. The task reports no change, with a warning, "
            "and revokes nothing." in text
        )
        assert "revokes nothing. It gives a warning, see I(resource_name)." in text
