# Copyright: (c) 2026, Everpure Ansible Team <pure-ansible-team@everpuredata.com>
# GNU General Public License v3.0+ (see COPYING.GPLv3 or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Unit tests for the public key, role, policy, service-account and
authorization-model handling of the purefb_user module."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import fnmatch
import sys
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
sys.modules[
    "ansible_collections.everpure.flashblade.plugins.module_utils.time_utils"
] = MagicMock()

from plugins.modules.purefb_user import (
    parse_public_keys,
    validate_name,
    validate_public_key,
    public_key_changed,
    create_local_user,
    get_user,
    get_role_name,
    get_policy_names,
    role_change,
    requested_policy_names,
    refuse_policy_pattern,
    policy_change,
    converge_policies,
    validate_account_params,
    check_version_gates,
    check_admin_type,
    new_admin_post,
    set_authorization_model,
    update_ad_user,
    delete_local_user,
    main,
)


class _Version:
    """Comparable stand-in for LooseVersion, which the mocked module_utils hides"""

    def __init__(self, text):
        self.parts = tuple(int(part) for part in str(text).split("."))

    def __gt__(self, other):
        return self.parts > other.parts

    def __le__(self, other):
        return self.parts <= other.parts


RSA_KEY = "ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAABAQC7abcd0" + "A" * 40 + "= user@host"
RSA_KEY_NO_COMMENT = " ".join(RSA_KEY.split()[:2])
OTHER_RSA_KEY = "ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAABAQDothr" + "B" * 40 + "= user@host"
ED25519_KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIG" + "C" * 40 + " user@host"
PEM_KEY = (
    "-----BEGIN PUBLIC KEY-----\n"
    "MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEA0Z3VS5JJcds3xfn/ygWy\n"
    "F8yn4b1PHWt0u2B9Nwm3UJDCSXxTRIkqQyjfZ6E7T3vb9mx1gV/qXrvXGm4K7zzj\n"
    "QIDAQAB\n"
    "-----END PUBLIC KEY-----"
)


def _params(**overrides):
    params = {
        "name": "qa-admin",
        "state": "present",
        "role": None,
        "password": None,
        "old_password": None,
        "api": False,
        "timeout": "0",
        "public_key": None,
        "clear_lock": False,
        "ad_user": False,
        "admin_type": None,
        "management_access_policies": None,
        "authorization_model": None,
    }
    params.update(overrides)
    return params


def _module(**overrides):
    module = Mock()
    module.params = _params(**overrides)
    module.check_mode = False
    module.exit_json = Mock(side_effect=SystemExit)
    module.fail_json = Mock(side_effect=SystemExit)
    return module


def _reference(name):
    reference = Mock()
    reference.name = name
    return reference


def _user(
    public_key=None,
    role="storage_admin",
    policies=None,
    admin_type="local-user",
    authorization_model="static",
    name="qa-admin",
):
    """A local admin as GET admins returns it.

    ``role`` is the legacy role name, or None for an admin managed by
    management access policies; ``policies`` are the policy names.
    """
    user = Mock()
    user.name = name
    user.is_local = True
    user.locked = False
    user.role = _reference(role) if role else None
    if policies is None:
        policies = [role] if role else []
    user.management_access_policies = [_reference(name) for name in policies]
    user.public_key = public_key
    user.api_token = None
    user.admin_type = admin_type
    user.authorization_model = authorization_model
    return user


def _remote_user(
    policies=("array_admin",),
    authorization_model="dynamic",
    token=False,
    name="qa-admin",
):
    """A remote (directory service) admin as GET admins returns it"""
    user = _user(
        role=None,
        policies=list(policies),
        admin_type="remote-user",
        authorization_model=authorization_model,
        name=name,
    )
    user.is_local = False
    if token:
        user.api_token = Mock()
        user.api_token.created_at = 1700000000000
        user.api_token.expires_at = None
    return user


def _cache_entry(name="qa-admin"):
    """The cached entry of a remote user as GET admins/cache returns it"""
    entry = Mock()
    entry.name = name
    return entry


def _answer(status=200, items=None, message=None):
    """An answer of the array, with its message when it refuses"""
    res = Mock()
    res.status_code = status
    res.items = items if items is not None else []
    res.errors = []
    if message is not None:
        error = Mock(spec=["message"])
        error.message = message
        res.errors = [error]
    return res


def _error_message(response, default="Unknown error"):
    """Stand-in for module_utils.common.get_error_message"""
    errors = getattr(response, "errors", None) or []
    return errors[0].message if errors else default


def _policy_calls(blade):
    """The attach/detach calls made on the blade, in order"""
    return [
        name
        for name, args, kwargs in blade.mock_calls
        if name
        in (
            "post_management_access_policies_admins",
            "delete_management_access_policies_admins",
        )
    ]


def _token_module(name="svc-ansible"):
    module = Mock()
    module.check_mode = False
    module.params = {"name": name, "timeout": "0"}
    module.fail_json = Mock(side_effect=SystemExit("fail_json called"))
    return module


def _token_response(status, token=None):
    res = Mock()
    res.status_code = status
    if token is not None:
        res.items = [Mock(api_token=Mock(token=token))]
    return res


class TestCreateApiToken:
    """Purity//FB 4.8.8 was seen to answer "API token already created" to a
    create that followed the delete of the previous token; the module waits
    and asks once more before giving up."""

    @patch("plugins.modules.purefb_user.time.sleep")
    @patch("plugins.modules.purefb_user.get_error_message")
    def test_first_try_succeeds(self, mock_err, mock_sleep):
        from plugins.modules.purefb_user import create_api_token

        blade = Mock()
        blade.post_admins_api_tokens.return_value = _token_response(200, "T-1")

        assert create_api_token(_token_module(), blade) == "T-1"
        assert blade.post_admins_api_tokens.call_count == 1
        mock_sleep.assert_not_called()
        mock_err.assert_not_called()

    @patch("plugins.modules.purefb_user.time.sleep")
    @patch(
        "plugins.modules.purefb_user.get_error_message",
        return_value="API token already created",
    )
    def test_already_created_is_retried_once(self, _err, mock_sleep):
        from plugins.modules.purefb_user import create_api_token

        blade = Mock()
        blade.post_admins_api_tokens.side_effect = [
            _token_response(400),
            _token_response(200, "T-2"),
        ]

        assert create_api_token(_token_module(), blade) == "T-2"
        calls = blade.post_admins_api_tokens.call_args_list
        assert len(calls) == 2 and calls[0] == calls[1]
        mock_sleep.assert_called_once()

    @patch("plugins.modules.purefb_user.time.sleep")
    @patch(
        "plugins.modules.purefb_user.get_error_message",
        return_value="API token already created",
    )
    def test_still_present_after_retry_fails(self, _err, mock_sleep):
        from plugins.modules.purefb_user import create_api_token

        module = _token_module()
        blade = Mock()
        blade.post_admins_api_tokens.return_value = _token_response(400)

        with pytest.raises(SystemExit):
            create_api_token(module, blade)
        assert blade.post_admins_api_tokens.call_count == 2
        assert "Failed to create API token" in module.fail_json.call_args[1]["msg"]

    @patch("plugins.modules.purefb_user.time.sleep")
    @patch(
        "plugins.modules.purefb_user.get_error_message",
        return_value="Permission denied",
    )
    def test_other_errors_are_not_retried(self, _err, mock_sleep):
        from plugins.modules.purefb_user import create_api_token

        module = _token_module()
        blade = Mock()
        blade.post_admins_api_tokens.return_value = _token_response(400)

        with pytest.raises(SystemExit):
            create_api_token(module, blade)
        assert blade.post_admins_api_tokens.call_count == 1
        mock_sleep.assert_not_called()


class TestParsePublicKeys:
    def test_single_key_with_comment(self):
        assert parse_public_keys(RSA_KEY) == [
            ("ssh-rsa", RSA_KEY.split()[1]),
        ]

    def test_two_keys_and_blank_lines(self):
        text = "\n" + RSA_KEY + "\n\n" + ED25519_KEY + "\n"
        assert parse_public_keys(text) == [
            ("ssh-rsa", RSA_KEY.split()[1]),
            ("ssh-ed25519", ED25519_KEY.split()[1]),
        ]

    def test_pem_block_is_not_openssh(self):
        assert parse_public_keys(PEM_KEY) is None

    def test_empty_and_none(self):
        assert parse_public_keys("") == []
        assert parse_public_keys(None) == []


class TestValidateName:
    """User accounts are array-level objects. A realm-qualified name is
    refused with a message of its own, any other invalid name with the name
    rule, both before the array is contacted."""

    @pytest.mark.parametrize(
        "name",
        [
            "realm-a::svc",
            "realm-a::qa-admin",
            "outer::inner::svc",
            "::svc",
            "svc::",
            "Realm-A::Svc",
        ],
    )
    def test_realm_qualified_name_gets_the_realm_message(self, name):
        module = _module(name=name)
        with pytest.raises(SystemExit):
            validate_name(module)
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "'{0}'".format(name) in msg
        assert "array-level" in msg
        assert "realm::name" in msg
        assert "management_access_policies" in msg
        assert "name must contain" not in msg

    @pytest.mark.parametrize(
        "name",
        [
            "",
            "Qa-Admin",
            "qa_admin",
            "qa.admin",
            "qa:admin",
            "qa admin",
            "qa,admin",
            "qa*",
            "-qa",
            "qa-",
            "a" * 33,
        ],
    )
    def test_other_invalid_name_gets_the_name_rule(self, name):
        module = _module(name=name)
        with pytest.raises(SystemExit):
            validate_name(module)
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "name must contain a minimum of 1 and a maximum of 32" in msg
        assert "array-level" not in msg

    @pytest.mark.parametrize("name", ["qa-admin", "a", "7", "pureuser", "a" * 32])
    def test_one_line_break_at_the_end_is_dropped(self, name):
        """A YAML block scalar leaves a line break at the end of the name
        and the array ignores it: the module goes on with the name of the
        account."""
        module = _module(name=name + "\n")
        validate_name(module)
        module.fail_json.assert_not_called()
        assert module.params["name"] == name

    @pytest.mark.parametrize(
        "name",
        [
            "qa-admin\r\n",
            "qa-admin\n\n",
            "qa-admin\r",
            "qa-admin ",
            "qa-admin \n",
            "qa-admin\t",
            "\nqa-admin",
            " qa-admin",
            "\tqa-admin",
            "qa\nadmin",
            "qa\nadmin\n",
            "qa-\n",
            "a" * 33 + "\n",
            "\n",
        ],
    )
    def test_name_with_other_white_space_gets_the_name_rule(self, name):
        """Only one line break at the end of the name is ignored."""
        module = _module(name=name)
        with pytest.raises(SystemExit):
            validate_name(module)
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "name must contain a minimum of 1 and a maximum of 32" in msg

    def test_realm_qualified_name_followed_by_a_line_break_gets_the_realm_message(
        self,
    ):
        module = _module(name="realm-a::svc\n")
        with pytest.raises(SystemExit):
            validate_name(module)
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "'realm-a::svc'" in msg
        assert "array-level" in msg

    @pytest.mark.parametrize(
        "name", ["a", "7", "qa-admin", "svc-2", "a-b-c", "realm-a-svc", "a" * 32]
    )
    def test_valid_name_passes(self, name):
        module = _module(name=name)
        validate_name(module)
        module.fail_json.assert_not_called()
        assert module.params["name"] == name


class TestValidatePublicKey:
    def test_pem_is_rejected_with_a_format_message(self):
        module = _module(public_key=PEM_KEY)
        try:
            validate_public_key(module)
        except SystemExit:
            pass
        module.fail_json.assert_called_once()
        assert "OpenSSH" in module.fail_json.call_args[1]["msg"]

    def test_more_than_two_keys_is_rejected(self):
        module = _module(public_key="\n".join([RSA_KEY, ED25519_KEY, OTHER_RSA_KEY]))
        try:
            validate_public_key(module)
        except SystemExit:
            pass
        module.fail_json.assert_called_once()

    def test_openssh_keys_pass(self):
        module = _module(public_key=RSA_KEY + "\n" + ED25519_KEY)
        validate_public_key(module)
        module.fail_json.assert_not_called()

    def test_none_and_empty_pass(self):
        module = _module(public_key=None)
        validate_public_key(module)
        module.params["public_key"] = ""
        validate_public_key(module)
        module.fail_json.assert_not_called()


class TestPublicKeyChanged:
    def test_not_requested(self):
        assert public_key_changed(_module(public_key=None), _user(RSA_KEY)) is False

    def test_same_key_different_comment_or_whitespace(self):
        module = _module(public_key=RSA_KEY_NO_COMMENT + "\n")
        assert public_key_changed(module, _user(RSA_KEY)) is False

    def test_same_two_keys_in_other_order(self):
        module = _module(public_key=ED25519_KEY + "\n" + RSA_KEY)
        assert public_key_changed(module, _user(RSA_KEY + "\n" + ED25519_KEY)) is False

    def test_different_key(self):
        module = _module(public_key=OTHER_RSA_KEY)
        assert public_key_changed(module, _user(RSA_KEY)) is True

    def test_first_key_on_user_without_one(self):
        module = _module(public_key=RSA_KEY)
        assert public_key_changed(module, _user(None)) is True

    def test_clearing(self):
        module = _module(public_key="")
        assert public_key_changed(module, _user(None)) is False
        assert public_key_changed(module, _user(RSA_KEY)) is True

    def test_masked_key_counts_as_present(self):
        module = _module(public_key=RSA_KEY)
        assert public_key_changed(module, _user("****")) is False
        module.params["public_key"] = ""
        assert public_key_changed(module, _user("****")) is True


class TestCreateLocalUserPublicKey:
    def test_existing_user_same_key_is_idempotent(self):
        module = _module(public_key=RSA_KEY)
        blade = Mock()
        try:
            create_local_user(module, blade, _user(RSA_KEY_NO_COMMENT))
        except SystemExit:
            pass
        blade.patch_admins.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    @patch("plugins.modules.purefb_user.AdminPatch")
    def test_existing_user_new_key_is_patched_once(self, mock_admin_patch):
        module = _module(public_key=RSA_KEY + "\n")
        blade = Mock()
        blade.patch_admins.return_value.status_code = 200
        try:
            create_local_user(module, blade, _user(None))
        except SystemExit:
            pass
        blade.patch_admins.assert_called_once()
        assert mock_admin_patch.call_args[1]["public_key"] == RSA_KEY
        assert module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_user.AdminPatch")
    def test_check_mode_reports_without_patching(self, mock_admin_patch):
        module = _module(public_key=RSA_KEY)
        module.check_mode = True
        blade = Mock()
        try:
            create_local_user(module, blade, _user(None))
        except SystemExit:
            pass
        blade.patch_admins.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True


class TestRoleHelpers:
    def test_legacy_role_name(self):
        assert get_role_name(_user(role="array_admin")) == "array_admin"

    def test_null_role_name(self):
        assert get_role_name(_user(role=None, policies=["readonly"])) is None
        assert get_role_name(Mock(spec=[])) is None

    def test_policy_names_are_sorted(self):
        user = _user(role=None, policies=["storage_admin", "readonly"])
        assert get_policy_names(user) == ["readonly", "storage_admin"]

    def test_policy_names_tolerate_none_and_unnamed(self):
        assert get_policy_names(Mock(spec=[])) == []
        user = _user(role=None, policies=[])
        user.management_access_policies = None
        assert get_policy_names(user) == []
        user.management_access_policies = [_reference("readonly"), Mock(spec=[])]
        assert get_policy_names(user) == ["readonly"]


class TestRoleChange:
    def test_no_role_requested(self):
        assert role_change(_module(role=None), _user()) is False

    def test_remote_user_is_ignored(self):
        user = _user(role=None, policies=["readonly", "storage_admin"])
        user.is_local = False
        assert role_change(_module(role="array_admin"), user) is False

    def test_legacy_role_differs(self):
        assert role_change(_module(role="array_admin"), _user()) is True

    def test_legacy_role_same(self):
        assert role_change(_module(role="storage_admin"), _user()) is False

    def test_null_role_with_requested_policy_is_satisfied_with_a_warning(self):
        module = _module(role="readonly")
        user = _user(role=None, policies=["readonly", "storage_admin"])
        assert role_change(module, user) is False
        module.fail_json.assert_not_called()
        module.warn.assert_called_once()
        msg = module.warn.call_args[0][0]
        assert "['storage_admin']" in msg
        assert "purefb_mgmt_role" in msg

    def test_null_role_with_only_the_requested_policy_does_not_warn(self):
        module = _module(role="readonly")
        user = _user(role=None, policies=["readonly"])
        assert role_change(module, user) is False
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()

    def test_null_role_without_requested_policy_fails(self):
        module = _module(role="array_admin")
        user = _user(role=None, policies=["readonly", "storage_admin"])
        try:
            role_change(module, user)
        except SystemExit:
            pass
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "purefb_mgmt_role" in msg
        assert "readonly" in msg and "storage_admin" in msg

    def test_null_role_without_policies_fails(self):
        module = _module(role="readonly")
        user = _user(role=None, policies=[])
        try:
            role_change(module, user)
        except SystemExit:
            pass
        module.fail_json.assert_called_once()


class TestCreateLocalUserRole:
    def test_null_role_same_policy_is_idempotent(self):
        module = _module(role="readonly")
        blade = Mock()
        try:
            create_local_user(
                module, blade, _user(role=None, policies=["readonly", "storage_admin"])
            )
        except SystemExit:
            pass
        blade.patch_admins.assert_not_called()
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    def test_null_role_other_role_fails_before_any_patch(self):
        module = _module(role="array_admin")
        blade = Mock()
        try:
            create_local_user(
                module, blade, _user(role=None, policies=["readonly", "storage_admin"])
            )
        except SystemExit:
            pass
        blade.patch_admins.assert_not_called()
        module.fail_json.assert_called_once()
        module.exit_json.assert_not_called()

    @patch("plugins.modules.purefb_user.ReferenceWritable")
    @patch("plugins.modules.purefb_user.AdminPatch")
    def test_legacy_role_change_is_patched_once(self, mock_patch, mock_reference):
        module = _module(role="array_admin")
        blade = Mock()
        blade.patch_admins.return_value.status_code = 200
        try:
            create_local_user(module, blade, _user(role="readonly"))
        except SystemExit:
            pass
        blade.patch_admins.assert_called_once()
        assert blade.patch_admins.call_args[1]["names"] == ["qa-admin"]
        mock_reference.assert_called_once_with(name="array_admin")
        assert mock_patch.call_args[1]["role"] is mock_reference.return_value
        assert module.exit_json.call_args[1]["changed"] is True

    def test_legacy_role_same_is_idempotent(self):
        module = _module(role="readonly")
        blade = Mock()
        try:
            create_local_user(module, blade, _user(role="readonly"))
        except SystemExit:
            pass
        blade.patch_admins.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    def test_legacy_role_change_check_mode(self):
        module = _module(role="array_admin")
        module.check_mode = True
        blade = Mock()
        try:
            create_local_user(module, blade, _user(role="readonly"))
        except SystemExit:
            pass
        blade.patch_admins.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_user.AdminPatch")
    def test_legacy_role_patch_error_fails(self, mock_patch):
        module = _module(role="array_admin")
        blade = Mock()
        blade.patch_admins.return_value.status_code = 400
        try:
            create_local_user(module, blade, _user(role="readonly"))
        except SystemExit:
            pass
        module.fail_json.assert_called_once()
        assert "role" in module.fail_json.call_args[1]["msg"]

    def test_pureuser_role_is_warned_not_patched(self):
        module = _module(name="pureuser", role="readonly")
        blade = Mock()
        try:
            create_local_user(module, blade, _user(role="array_admin"))
        except SystemExit:
            pass
        blade.patch_admins.assert_not_called()
        module.warn.assert_called_once_with("Role for 'pureuser' cannot be modified.")
        assert module.exit_json.call_args[1]["changed"] is False

    def test_pureuser_null_role_is_warned_not_failed(self):
        module = _module(name="pureuser", role="storage_admin")
        blade = Mock()
        try:
            create_local_user(
                module, blade, _user(role=None, policies=["array_admin", "readonly"])
            )
        except SystemExit:
            pass
        blade.patch_admins.assert_not_called()
        module.fail_json.assert_not_called()
        module.warn.assert_called_once_with("Role for 'pureuser' cannot be modified.")
        assert module.exit_json.call_args[1]["changed"] is False

    def test_pureuser_same_legacy_role_is_silent(self):
        module = _module(name="pureuser", role="array_admin")
        blade = Mock()
        try:
            create_local_user(module, blade, _user(role="array_admin"))
        except SystemExit:
            pass
        blade.patch_admins.assert_not_called()
        module.warn.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False


def _fails(func, module, *args):
    """Run func and return the fail_json message, or None when it passed"""
    try:
        func(module, *args)
    except SystemExit:
        pass
    if module.fail_json.called:
        return module.fail_json.call_args[1]["msg"]
    return None


class TestValidateAccountParams:
    def test_service_account_alone_passes(self):
        module = _module(admin_type="service-account")
        assert _fails(validate_account_params, module) is None

    def test_service_account_with_policies_and_api_passes(self):
        module = _module(
            admin_type="service-account",
            management_access_policies=["readonly"],
            api=True,
        )
        assert _fails(validate_account_params, module) is None

    def test_service_account_with_password_fails(self):
        module = _module(admin_type="service-account", password="secret")
        assert "REST-only" in _fails(validate_account_params, module)

    def test_service_account_with_old_password_fails(self):
        module = _module(admin_type="service-account", old_password="secret")
        assert "REST-only" in _fails(validate_account_params, module)

    def test_service_account_with_public_key_fails(self):
        module = _module(admin_type="service-account", public_key=RSA_KEY)
        assert "REST-only" in _fails(validate_account_params, module)

    def test_service_account_cannot_be_remote(self):
        module = _module(admin_type="service-account", ad_user=True)
        assert "remote" in _fails(validate_account_params, module)

    def test_authorization_model_needs_ad_user(self):
        module = _module(authorization_model="static", management_access_policies=[])
        assert "ad_user" in _fails(validate_account_params, module)

    def test_remote_policies_need_static(self):
        module = _module(ad_user=True, management_access_policies=["readonly"])
        assert "authorization_model static" in _fails(validate_account_params, module)
        module = _module(
            ad_user=True,
            authorization_model="dynamic",
            management_access_policies=["readonly"],
        )
        assert "authorization_model static" in _fails(validate_account_params, module)

    def test_static_needs_policies(self):
        module = _module(ad_user=True, authorization_model="static")
        assert "requires management_access_policies" in _fails(
            validate_account_params, module
        )

    def test_static_with_empty_list_passes(self):
        module = _module(
            ad_user=True, authorization_model="static", management_access_policies=[]
        )
        assert _fails(validate_account_params, module) is None

    def test_static_refuses_api_and_public_key(self):
        module = _module(
            ad_user=True,
            authorization_model="static",
            management_access_policies=["readonly"],
            api=True,
        )
        assert "API token" in _fails(validate_account_params, module)
        module = _module(
            ad_user=True,
            authorization_model="static",
            management_access_policies=["readonly"],
            public_key=RSA_KEY,
        )
        assert "API token" in _fails(validate_account_params, module)

    def test_static_allows_clearing_a_public_key(self):
        module = _module(
            ad_user=True,
            authorization_model="static",
            management_access_policies=["readonly"],
            public_key="",
        )
        assert _fails(validate_account_params, module) is None

    def test_dynamic_without_policies_passes(self):
        module = _module(ad_user=True, authorization_model="dynamic", api=True)
        assert _fails(validate_account_params, module) is None

    def test_local_empty_policies_fails(self):
        module = _module(management_access_policies=[])
        assert "at least one policy" in _fails(validate_account_params, module)

    def test_local_user_with_policies_and_password_passes(self):
        module = _module(management_access_policies=["readonly"], password="secret")
        assert _fails(validate_account_params, module) is None


@patch("plugins.modules.purefb_user.LooseVersion", _Version)
class TestVersionGates:
    def test_local_user_gate(self):
        module = _module()
        assert "upgraded" in _fails(check_version_gates, module, "2.14")
        assert _fails(check_version_gates, _module(), "2.15") is None

    def test_policies_gate(self):
        module = _module(management_access_policies=["readonly"])
        msg = _fails(check_version_gates, module, "2.18")
        assert "management_access_policies" in msg and "2.19" in msg and "2.18" in msg
        module = _module(management_access_policies=["readonly"])
        assert _fails(check_version_gates, module, "2.19") is None

    def test_authorization_model_gate(self):
        module = _module(ad_user=True, authorization_model="dynamic")
        msg = _fails(check_version_gates, module, "2.23")
        assert "authorization_model" in msg and "2.24" in msg
        module = _module(ad_user=True, authorization_model="dynamic")
        assert _fails(check_version_gates, module, "2.24") is None

    def test_service_account_gate(self):
        module = _module(admin_type="service-account")
        msg = _fails(check_version_gates, module, "2.25")
        assert "service-account" in msg and "2.26" in msg
        module = _module(admin_type="service-account")
        assert _fails(check_version_gates, module, "2.26") is None

    def test_local_user_type_is_not_gated(self):
        module = _module(admin_type="local-user")
        assert _fails(check_version_gates, module, "2.15") is None


class TestPolicyHelpers:
    def test_requested_names_drop_duplicates_without_regard_to_case(self):
        module = _module(
            management_access_policies=["Readonly", "readonly", "ops_admin"]
        )
        assert requested_policy_names(module) == ["Readonly", "ops_admin"]
        assert requested_policy_names(_module()) == []

    def test_same_set_in_other_case_and_order_is_no_change(self):
        module = _module(management_access_policies=["Storage_Admin", "READONLY"])
        user = _user(role=None, policies=["readonly", "storage_admin"])
        assert policy_change(module, user) == ([], [])

    def test_add_and_remove_are_sorted_and_use_the_array_spelling(self):
        module = _module(management_access_policies=["ops_admin", "Array_Admin"])
        user = _user(role=None, policies=["storage_admin", "Readonly"])
        assert policy_change(module, user) == (
            ["Array_Admin", "ops_admin"],
            ["Readonly", "storage_admin"],
        )

    def test_converge_without_request_is_no_change(self):
        blade = Mock()
        assert converge_policies(_module(), blade, _user()) is False
        assert _policy_calls(blade) == []


class TestNewAdminPost:
    @patch("plugins.modules.purefb_user.ReferenceWritable")
    @patch("plugins.modules.purefb_user.AdminPost")
    def test_local_user_gets_default_role_and_password(self, mock_post, mock_ref):
        new_admin_post(_module(password="secret"))
        mock_ref.assert_called_once_with(name="readonly")
        assert mock_post.call_args[1] == {
            "role": mock_ref.return_value,
            "password": "secret",
        }

    @patch("plugins.modules.purefb_user.ReferenceWritable")
    @patch("plugins.modules.purefb_user.AdminPost")
    def test_local_user_with_policies_sends_no_role(self, mock_post, mock_ref):
        new_admin_post(
            _module(management_access_policies=["ops_admin", "readonly"], password="s")
        )
        assert [c[1]["name"] for c in mock_ref.call_args_list] == [
            "ops_admin",
            "readonly",
        ]
        body = mock_post.call_args[1]
        assert "role" not in body and "admin_type" not in body
        assert body["password"] == "s"
        assert body["management_access_policies"] == [mock_ref.return_value] * 2

    @patch("plugins.modules.purefb_user.ReferenceWritable")
    @patch("plugins.modules.purefb_user.AdminPost")
    def test_service_account_sends_type_and_no_password(self, mock_post, mock_ref):
        new_admin_post(
            _module(
                admin_type="service-account", management_access_policies=["readonly"]
            )
        )
        body = mock_post.call_args[1]
        assert body["admin_type"] == "service-account"
        assert "password" not in body and "role" not in body
        assert body["management_access_policies"] == [mock_ref.return_value]

    @patch("plugins.modules.purefb_user.ReferenceWritable")
    @patch("plugins.modules.purefb_user.AdminPost")
    def test_service_account_with_role(self, mock_post, mock_ref):
        new_admin_post(_module(admin_type="service-account", role="storage_admin"))
        mock_ref.assert_called_once_with(name="storage_admin")
        assert mock_post.call_args[1] == {
            "role": mock_ref.return_value,
            "admin_type": "service-account",
        }


class TestCreateAccount:
    @patch("plugins.modules.purefb_user.new_admin_post")
    def test_new_account_is_posted_from_the_body_helper(self, mock_body):
        module = _module(
            admin_type="service-account", management_access_policies=["readonly"]
        )
        blade = Mock()
        blade.post_admins.return_value.status_code = 200
        try:
            create_local_user(module, blade, None)
        except SystemExit:
            pass
        blade.post_admins.assert_called_once_with(
            names=["qa-admin"], admin=mock_body.return_value
        )
        blade.post_admins_api_tokens.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True
        assert module.exit_json.call_args[1]["user_info"] == "No API token created"

    @patch("plugins.modules.purefb_user.new_admin_post")
    def test_new_service_account_with_api_gets_a_token_after_the_post(self, mock_body):
        module = _module(admin_type="service-account", api=True)
        blade = Mock()
        blade.post_admins.return_value.status_code = 200
        blade.post_admins_api_tokens.return_value.status_code = 200
        token = Mock()
        token.api_token.token = "T-secret"
        blade.post_admins_api_tokens.return_value.items = [token]
        try:
            create_local_user(module, blade, None)
        except SystemExit:
            pass
        names = [
            c[0]
            for c in blade.mock_calls
            if c[0] in ("post_admins", "post_admins_api_tokens")
        ]
        assert names == ["post_admins", "post_admins_api_tokens"]
        assert blade.post_admins_api_tokens.call_args[1]["admin_names"] == ["qa-admin"]
        assert module.exit_json.call_args[1]["user_info"] == "T-secret"

    @patch("plugins.modules.purefb_user.new_admin_post")
    def test_new_account_check_mode_posts_nothing(self, mock_body):
        module = _module(admin_type="service-account")
        module.check_mode = True
        blade = Mock()
        try:
            create_local_user(module, blade, None)
        except SystemExit:
            pass
        blade.post_admins.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_user.new_admin_post")
    def test_new_account_post_error_fails(self, mock_body):
        module = _module(management_access_policies=["readonly"])
        blade = Mock()
        blade.post_admins.return_value.status_code = 400
        try:
            create_local_user(module, blade, None)
        except SystemExit:
            pass
        module.fail_json.assert_called_once()
        assert "Failed to create user qa-admin" in module.fail_json.call_args[1]["msg"]


class TestExistingAccountPolicies:
    def test_same_policies_is_idempotent(self):
        module = _module(management_access_policies=["readonly", "Storage_Admin"])
        blade = Mock()
        user = _user(role=None, policies=["storage_admin", "readonly"])
        try:
            create_local_user(module, blade, user)
        except SystemExit:
            pass
        assert _policy_calls(blade) == []
        assert module.exit_json.call_args[1]["changed"] is False

    def test_policy_change_attaches_before_detaching(self):
        module = _module(management_access_policies=["ops_admin"])
        blade = Mock()
        blade.post_management_access_policies_admins.return_value.status_code = 200
        blade.delete_management_access_policies_admins.return_value.status_code = 200
        user = _user(role=None, policies=["readonly", "storage_admin"])
        try:
            create_local_user(module, blade, user)
        except SystemExit:
            pass
        assert _policy_calls(blade) == [
            "post_management_access_policies_admins",
            "delete_management_access_policies_admins",
        ]
        assert blade.post_management_access_policies_admins.call_args[1] == {
            "member_names": ["qa-admin"],
            "policy_names": ["ops_admin"],
        }
        assert blade.delete_management_access_policies_admins.call_args[1] == {
            "member_names": ["qa-admin"],
            "policy_names": ["readonly", "storage_admin"],
        }
        blade.patch_admins.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_adding_a_policy_detaches_nothing(self):
        module = _module(management_access_policies=["readonly", "storage_admin"])
        blade = Mock()
        blade.post_management_access_policies_admins.return_value.status_code = 200
        try:
            create_local_user(module, blade, _user(role="readonly"))
        except SystemExit:
            pass
        assert _policy_calls(blade) == ["post_management_access_policies_admins"]
        assert blade.post_management_access_policies_admins.call_args[1][
            "policy_names"
        ] == ["storage_admin"]
        assert module.exit_json.call_args[1]["changed"] is True

    def test_policy_change_check_mode(self):
        module = _module(management_access_policies=["ops_admin"])
        module.check_mode = True
        blade = Mock()
        try:
            create_local_user(module, blade, _user(role="readonly"))
        except SystemExit:
            pass
        assert _policy_calls(blade) == []
        assert module.exit_json.call_args[1]["changed"] is True

    def test_attach_error_fails_before_detaching(self):
        module = _module(management_access_policies=["ops_admin"])
        blade = Mock()
        blade.post_management_access_policies_admins.return_value.status_code = 400
        try:
            create_local_user(module, blade, _user(role="readonly"))
        except SystemExit:
            pass
        module.fail_json.assert_called_once()
        assert "attach" in module.fail_json.call_args[1]["msg"]
        blade.delete_management_access_policies_admins.assert_not_called()

    def test_detach_error_fails(self):
        module = _module(management_access_policies=["readonly"])
        blade = Mock()
        blade.delete_management_access_policies_admins.return_value.status_code = 400
        user = _user(role=None, policies=["readonly", "storage_admin"])
        try:
            create_local_user(module, blade, user)
        except SystemExit:
            pass
        module.fail_json.assert_called_once()
        assert "detach" in module.fail_json.call_args[1]["msg"]

    def test_remote_user_without_ad_user_is_refused(self):
        module = _module(management_access_policies=["readonly"])
        blade = Mock()
        try:
            create_local_user(module, blade, _remote_user())
        except SystemExit:
            pass
        module.fail_json.assert_called_once()
        assert "remote user" in module.fail_json.call_args[1]["msg"]
        assert _policy_calls(blade) == []
        blade.patch_admins.assert_not_called()

    def test_password_without_old_password_exits_before_comparing(self):
        module = _module(password="secret", management_access_policies=["ops_admin"])
        blade = Mock()
        try:
            create_local_user(module, blade, _user(role="readonly"))
        except SystemExit:
            pass
        assert _policy_calls(blade) == []
        assert module.exit_json.call_args[1] == {
            "changed": False,
            "user_info": "No API token created",
        }

    def test_pureuser_policies_are_warned_not_changed(self):
        module = _module(name="pureuser", management_access_policies=["readonly"])
        blade = Mock()
        try:
            create_local_user(module, blade, _user(role="array_admin"))
        except SystemExit:
            pass
        assert _policy_calls(blade) == []
        module.warn.assert_called_once()
        assert "pureuser" in module.warn.call_args[0][0]
        assert module.exit_json.call_args[1]["changed"] is False

    def test_pureuser_same_policies_is_silent(self):
        module = _module(name="pureuser", management_access_policies=["array_admin"])
        blade = Mock()
        try:
            create_local_user(module, blade, _user(role="array_admin"))
        except SystemExit:
            pass
        module.warn.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False


class TestExistingAccountType:
    def test_type_mismatch_fails_before_any_call(self):
        module = _module(admin_type="service-account")
        blade = Mock()
        try:
            create_local_user(module, blade, _user(admin_type="local-user"))
        except SystemExit:
            pass
        module.fail_json.assert_called_once()
        assert "cannot be changed" in module.fail_json.call_args[1]["msg"]
        assert blade.mock_calls == []
        module.exit_json.assert_not_called()

    def test_matching_type_passes(self):
        module = _module(admin_type="service-account")
        assert (
            _fails(check_admin_type, module, _user(admin_type="service-account"))
            is None
        )

    def test_unknown_type_on_an_old_array_passes(self):
        module = _module(admin_type="local-user")
        assert _fails(check_admin_type, module, _user(admin_type=None)) is None

    def test_service_account_rejects_a_password_without_admin_type(self):
        module = _module(password="new", old_password="old")
        blade = Mock()
        try:
            create_local_user(module, blade, _user(admin_type="service-account"))
        except SystemExit:
            pass
        module.fail_json.assert_called_once()
        assert "REST-only" in module.fail_json.call_args[1]["msg"]
        blade.patch_admins.assert_not_called()

    def test_service_account_rejects_a_public_key(self):
        module = _module(public_key=RSA_KEY)
        assert "REST-only" in _fails(
            check_admin_type, module, _user(admin_type="service-account")
        )

    def test_service_account_token_rotation_is_allowed(self):
        module = _module(api=True)
        blade = Mock()
        blade.post_admins_api_tokens.return_value.status_code = 200
        token = Mock()
        token.api_token.token = "T-new"
        blade.post_admins_api_tokens.return_value.items = [token]
        try:
            create_local_user(module, blade, _user(admin_type="service-account"))
        except SystemExit:
            pass
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True
        assert module.exit_json.call_args[1]["user_info"] == "T-new"


class TestAuthorizationModel:
    @patch("plugins.modules.purefb_user.ReferenceWritable")
    @patch("plugins.modules.purefb_user.AdminPatch")
    def test_static_on_dynamic_user_patches_model_with_policies(
        self, mock_patch, mock_ref
    ):
        module = _module(
            ad_user=True,
            authorization_model="static",
            management_access_policies=["ops_admin", "readonly"],
        )
        blade = Mock()
        blade.patch_admins.return_value.status_code = 200
        assert set_authorization_model(module, blade, _remote_user()) is True
        blade.patch_admins.assert_called_once()
        assert blade.patch_admins.call_args[1]["names"] == ["qa-admin"]
        assert mock_patch.call_args[1] == {
            "authorization_model": "static",
            "management_access_policies": [mock_ref.return_value] * 2,
        }
        assert [c[1]["name"] for c in mock_ref.call_args_list] == [
            "ops_admin",
            "readonly",
        ]
        assert _policy_calls(blade) == []

    @patch("plugins.modules.purefb_user.AdminPatch")
    def test_static_on_unknown_user_patches(self, mock_patch):
        module = _module(
            ad_user=True, authorization_model="static", management_access_policies=[]
        )
        blade = Mock()
        blade.patch_admins.return_value.status_code = 200
        assert set_authorization_model(module, blade, None) is True
        assert mock_patch.call_args[1]["management_access_policies"] == []

    def test_static_on_user_with_token_fails_before_patching(self):
        module = _module(
            ad_user=True, authorization_model="static", management_access_policies=[]
        )
        blade = Mock()
        msg = _fails(set_authorization_model, module, blade, _remote_user(token=True))
        assert "API token or public key" in msg
        blade.patch_admins.assert_not_called()

    def test_static_on_user_with_public_key_fails_before_patching(self):
        module = _module(
            ad_user=True, authorization_model="static", management_access_policies=[]
        )
        blade = Mock()
        user = _remote_user()
        user.public_key = "****"
        msg = _fails(set_authorization_model, module, blade, user)
        assert "API token or public key" in msg
        blade.patch_admins.assert_not_called()

    def test_static_on_static_user_with_same_policies_is_idempotent(self):
        module = _module(
            ad_user=True,
            authorization_model="static",
            management_access_policies=["Array_Admin"],
        )
        blade = Mock()
        user = _remote_user(authorization_model="static")
        assert set_authorization_model(module, blade, user) is False
        assert blade.mock_calls == []

    def test_static_on_static_user_converges_through_membership(self):
        module = _module(
            ad_user=True,
            authorization_model="static",
            management_access_policies=["readonly"],
        )
        blade = Mock()
        blade.post_management_access_policies_admins.return_value.status_code = 200
        blade.delete_management_access_policies_admins.return_value.status_code = 200
        user = _remote_user(authorization_model="static")
        assert set_authorization_model(module, blade, user) is True
        blade.patch_admins.assert_not_called()
        assert _policy_calls(blade) == [
            "post_management_access_policies_admins",
            "delete_management_access_policies_admins",
        ]
        assert blade.delete_management_access_policies_admins.call_args[1][
            "policy_names"
        ] == ["array_admin"]

    def test_static_check_mode_writes_nothing(self):
        module = _module(
            ad_user=True, authorization_model="static", management_access_policies=[]
        )
        module.check_mode = True
        blade = Mock()
        assert set_authorization_model(module, blade, _remote_user()) is True
        assert blade.mock_calls == []

    @patch("plugins.modules.purefb_user.AdminPatch")
    def test_static_patch_error_fails(self, mock_patch):
        module = _module(
            ad_user=True, authorization_model="static", management_access_policies=[]
        )
        blade = Mock()
        blade.patch_admins.return_value.status_code = 400
        msg = _fails(set_authorization_model, module, blade, _remote_user())
        assert "statically authorized" in msg

    @patch("plugins.modules.purefb_user.AdminPatch")
    def test_dynamic_on_static_user_patches_model_alone(self, mock_patch):
        module = _module(ad_user=True, authorization_model="dynamic")
        blade = Mock()
        blade.patch_admins.return_value.status_code = 200
        user = _remote_user(authorization_model="static")
        assert set_authorization_model(module, blade, user) is True
        mock_patch.assert_called_once_with(authorization_model="dynamic")
        blade.patch_admins.assert_called_once()

    def test_dynamic_on_dynamic_or_unknown_user_is_idempotent(self):
        module = _module(ad_user=True, authorization_model="dynamic")
        blade = Mock()
        assert set_authorization_model(module, blade, _remote_user()) is False
        assert set_authorization_model(module, blade, None) is False
        assert blade.mock_calls == []

    @patch("plugins.modules.purefb_user.AdminPatch")
    def test_dynamic_patch_error_fails(self, mock_patch):
        module = _module(ad_user=True, authorization_model="dynamic")
        blade = Mock()
        blade.patch_admins.return_value.status_code = 400
        user = _remote_user(authorization_model="static")
        msg = _fails(set_authorization_model, module, blade, user)
        assert "dynamic authorization" in msg

    @patch("plugins.modules.purefb_user.AdminPatch")
    def test_update_ad_user_reverts_before_issuing_a_token(self, mock_patch):
        module = _module(ad_user=True, authorization_model="dynamic", api=True)
        blade = Mock()
        blade.patch_admins.return_value.status_code = 200
        blade.post_admins_api_tokens.return_value.status_code = 200
        token = Mock()
        token.api_token.token = "T-new"
        blade.post_admins_api_tokens.return_value.items = [token]
        user = _remote_user(authorization_model="static")
        try:
            update_ad_user(module, blade, user)
        except SystemExit:
            pass
        names = [
            c[0]
            for c in blade.mock_calls
            if c[0] in ("patch_admins", "post_admins_api_tokens")
        ]
        assert names == ["patch_admins", "post_admins_api_tokens"]
        assert module.exit_json.call_args[1]["changed"] is True
        assert module.exit_json.call_args[1]["user_info"] == "T-new"

    def test_update_ad_user_without_model_is_unchanged(self):
        module = _module(ad_user=True)
        blade = Mock()
        try:
            update_ad_user(module, blade, _remote_user())
        except SystemExit:
            pass
        assert blade.mock_calls == []
        assert module.exit_json.call_args[1]["changed"] is False


REALM_POLICY = "realm-a-admins"
NOT_PERMITTED = "Operation not permitted."


def _realm_account(policies=(REALM_POLICY,)):
    """A service account as GET admins returns it when it holds no legacy
    role: only management access policies, here one whose rules are all
    scoped to a realm."""
    return _user(role=None, policies=list(policies), admin_type="service-account")


class TestRealmAdministrator:
    """An account is confined to a realm by the policies it holds. To the
    module such a policy is a policy name like any other; the account itself
    is an array-level object."""

    @patch("plugins.modules.purefb_user.ReferenceWritable")
    @patch("plugins.modules.purefb_user.AdminPost")
    def test_service_account_is_created_with_the_realm_policy(
        self, mock_post, mock_ref
    ):
        module = _module(
            name="realm-a-svc",
            admin_type="service-account",
            management_access_policies=[REALM_POLICY],
        )
        blade = Mock()
        blade.post_admins.return_value.status_code = 200
        with pytest.raises(SystemExit):
            create_local_user(module, blade, None)
        mock_ref.assert_called_once_with(name=REALM_POLICY)
        assert mock_post.call_args[1] == {
            "management_access_policies": [mock_ref.return_value],
            "admin_type": "service-account",
        }
        blade.post_admins.assert_called_once_with(
            names=["realm-a-svc"], admin=mock_post.return_value
        )
        assert _policy_calls(blade) == []
        assert module.exit_json.call_args[1]["changed"] is True

    @pytest.mark.parametrize("requested", [REALM_POLICY, "Realm-A-Admins"])
    def test_account_that_holds_the_realm_policy_is_unchanged(self, requested):
        module = _module(
            admin_type="service-account", management_access_policies=[requested]
        )
        blade = Mock()
        with pytest.raises(SystemExit):
            create_local_user(module, blade, _realm_account())
        assert blade.mock_calls == []
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    def test_widening_attaches_the_array_wide_policy_only(self):
        module = _module(management_access_policies=[REALM_POLICY, "readonly"])
        blade = Mock()
        blade.post_management_access_policies_admins.return_value.status_code = 200
        with pytest.raises(SystemExit):
            create_local_user(module, blade, _realm_account())
        assert _policy_calls(blade) == ["post_management_access_policies_admins"]
        assert blade.post_management_access_policies_admins.call_args[1] == {
            "member_names": ["qa-admin"],
            "policy_names": ["readonly"],
        }
        assert module.exit_json.call_args[1]["changed"] is True

    def test_narrowing_to_the_realm_policy_detaches_the_other_only(self):
        module = _module(management_access_policies=[REALM_POLICY])
        blade = Mock()
        blade.delete_management_access_policies_admins.return_value.status_code = 200
        with pytest.raises(SystemExit):
            create_local_user(
                module, blade, _realm_account(policies=("readonly", REALM_POLICY))
            )
        assert _policy_calls(blade) == ["delete_management_access_policies_admins"]
        assert blade.delete_management_access_policies_admins.call_args[1] == {
            "member_names": ["qa-admin"],
            "policy_names": ["readonly"],
        }
        assert module.exit_json.call_args[1]["changed"] is True

    def test_legacy_role_on_an_account_confined_to_a_realm_is_refused(self):
        module = _module(role="readonly")
        blade = Mock()
        with pytest.raises(SystemExit):
            create_local_user(module, blade, _realm_account())
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert REALM_POLICY in msg
        assert "no legacy role" in msg
        assert blade.mock_calls == []


@patch("plugins.modules.purefb_user.get_error_message")
class TestCallerConfinedToARealm:
    """The array refuses these requests of an account that is confined to a
    realm with a 400 "Operation not permitted."; the task fails with that
    message and sends nothing further."""

    def test_widening_its_own_policies_is_refused(self, mock_gem):
        mock_gem.return_value = NOT_PERMITTED
        module = _module(management_access_policies=[REALM_POLICY, "readonly"])
        blade = Mock()
        blade.post_management_access_policies_admins.return_value.status_code = 400
        with pytest.raises(SystemExit):
            create_local_user(module, blade, _realm_account())
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "Failed to attach management access policies ['readonly']" in msg
        assert NOT_PERMITTED in msg
        blade.delete_management_access_policies_admins.assert_not_called()
        module.exit_json.assert_not_called()

    def test_widening_its_own_policies_in_check_mode_sends_nothing(self, mock_gem):
        module = _module(management_access_policies=[REALM_POLICY, "readonly"])
        module.check_mode = True
        blade = Mock()
        with pytest.raises(SystemExit):
            create_local_user(module, blade, _realm_account())
        assert blade.mock_calls == []
        assert module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_user.new_admin_post")
    def test_creating_an_account_is_refused(self, mock_body, mock_gem):
        mock_gem.return_value = NOT_PERMITTED
        module = _module(
            admin_type="service-account", management_access_policies=[REALM_POLICY]
        )
        blade = Mock()
        blade.post_admins.return_value.status_code = 400
        with pytest.raises(SystemExit):
            create_local_user(module, blade, None)
        module.fail_json.assert_called_once_with(
            msg="Failed to create user qa-admin. Error: " + NOT_PERMITTED
        )
        blade.post_admins_api_tokens.assert_not_called()
        module.exit_json.assert_not_called()

    def test_replacing_its_own_token_is_refused_and_no_token_is_created(self, mock_gem):
        mock_gem.return_value = NOT_PERMITTED
        module = _module(api=True)
        blade = Mock()
        blade.delete_admins_api_tokens.return_value.status_code = 400
        user = _realm_account()
        user.api_token = Mock()
        user.api_token.created_at = 1700000000000
        user.api_token.expires_at = None
        with pytest.raises(SystemExit):
            create_local_user(module, blade, user)
        module.fail_json.assert_called_once_with(
            msg="Failed to delete original API token. Error: " + NOT_PERMITTED
        )
        blade.post_admins_api_tokens.assert_not_called()
        module.exit_json.assert_not_called()

    def test_deleting_itself_is_refused(self, mock_gem):
        mock_gem.return_value = NOT_PERMITTED
        module = _module(state="absent")
        blade = Mock()
        blade.delete_admins.return_value.status_code = 400
        with pytest.raises(SystemExit):
            delete_local_user(module, blade, _realm_account())
        module.fail_json.assert_called_once_with(
            msg="User Account qa-admin deletion failed. Error: " + NOT_PERMITTED
        )
        module.exit_json.assert_not_called()

    def test_an_account_it_is_not_shown_reads_as_absent(self, mock_gem):
        mock_gem.return_value = "Admin does not exist."
        module = _module(name="other-admin")
        blade = Mock()
        blade.get_admins.return_value.status_code = 400
        assert get_user(module, blade) is None
        blade.get_admins.assert_called_once_with(names=["other-admin"])
        module.fail_json.assert_not_called()


class TestGetUser:
    def _blade(self, status_code, items=None):
        blade = Mock()
        blade.get_admins.return_value.status_code = status_code
        if items is not None:
            blade.get_admins.return_value.items = items
        return blade

    def test_returns_the_admin(self):
        module = _module()
        user = _user()
        blade = self._blade(200, [user])
        assert get_user(module, blade) is user
        blade.get_admins.assert_called_once_with(names=["qa-admin"])
        module.fail_json.assert_not_called()

    def test_empty_answer_is_absent(self):
        module = _module()
        assert get_user(module, self._blade(200, [])) is None
        module.fail_json.assert_not_called()

    @patch("plugins.modules.purefb_user.get_error_message")
    def test_missing_admin_is_absent(self, mock_gem):
        mock_gem.return_value = "Admin does not exist."
        module = _module()
        assert get_user(module, self._blade(400)) is None
        module.fail_json.assert_not_called()

    @patch("plugins.modules.purefb_user.get_error_message")
    def test_other_error_fails_with_the_array_message(self, mock_gem):
        mock_gem.return_value = "Service unavailable."
        module = _module()
        try:
            get_user(module, self._blade(503))
        except SystemExit:
            pass
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "qa-admin" in msg
        assert "Service unavailable." in msg

    @patch("plugins.modules.purefb_user.get_error_message")
    def test_unknown_error_fails(self, mock_gem):
        mock_gem.return_value = "Unknown error"
        module = _module()
        try:
            get_user(module, self._blade(500))
        except SystemExit:
            pass
        module.fail_json.assert_called_once()


@patch("plugins.modules.purefb_user.LooseVersion", _Version)
@patch("plugins.modules.purefb_user.get_rest_api_version")
@patch("plugins.modules.purefb_user.get_system")
@patch("plugins.modules.purefb_user.AnsibleModule")
class TestMain:
    def _run(
        self, mock_ansible_module, mock_get_system, mock_api_version, version, **params
    ):
        module = _module(**params)
        mock_ansible_module.return_value = module
        blade = Mock()
        mock_get_system.return_value = blade
        mock_api_version.return_value = version
        return module, blade

    @patch("plugins.modules.purefb_user.get_error_message")
    def test_mutually_exclusive_role_and_policies(
        self, mock_gem, mock_ansible_module, mock_get_system, mock_api_version
    ):
        mock_gem.return_value = "Admin does not exist."
        module, blade = self._run(
            mock_ansible_module, mock_get_system, mock_api_version, "2.30"
        )
        blade.get_admins.return_value.status_code = 400
        blade.post_admins.return_value.status_code = 200
        try:
            main()
        except SystemExit:
            pass
        kwargs = mock_ansible_module.call_args[1]
        assert ["role", "management_access_policies"] in kwargs["mutually_exclusive"]
        assert kwargs["supports_check_mode"] is True

    def test_validation_fails_before_connecting(
        self, mock_ansible_module, mock_get_system, mock_api_version
    ):
        module, blade = self._run(
            mock_ansible_module,
            mock_get_system,
            mock_api_version,
            "2.30",
            admin_type="service-account",
            password="secret",
        )
        try:
            main()
        except SystemExit:
            pass
        module.fail_json.assert_called_once()
        mock_get_system.assert_not_called()

    def test_service_account_gate_fails_before_any_read_or_write(
        self, mock_ansible_module, mock_get_system, mock_api_version
    ):
        module, blade = self._run(
            mock_ansible_module,
            mock_get_system,
            mock_api_version,
            "2.25",
            admin_type="service-account",
        )
        try:
            main()
        except SystemExit:
            pass
        module.fail_json.assert_called_once()
        assert "2.26" in module.fail_json.call_args[1]["msg"]
        assert blade.mock_calls == []

    def test_policies_gate_fails_in_check_mode_too(
        self, mock_ansible_module, mock_get_system, mock_api_version
    ):
        module, blade = self._run(
            mock_ansible_module,
            mock_get_system,
            mock_api_version,
            "2.18",
            management_access_policies=["readonly"],
        )
        module.check_mode = True
        try:
            main()
        except SystemExit:
            pass
        module.fail_json.assert_called_once()
        assert "2.19" in module.fail_json.call_args[1]["msg"]
        assert blade.mock_calls == []

    @patch("plugins.modules.purefb_user.get_error_message")
    @patch("plugins.modules.purefb_user.new_admin_post")
    def test_creates_a_service_account(
        self,
        mock_body,
        mock_gem,
        mock_ansible_module,
        mock_get_system,
        mock_api_version,
    ):
        mock_gem.return_value = "Admin does not exist."
        module, blade = self._run(
            mock_ansible_module,
            mock_get_system,
            mock_api_version,
            "2.30",
            admin_type="service-account",
            management_access_policies=["readonly"],
        )
        blade.get_admins.return_value.status_code = 400
        blade.post_admins.return_value.status_code = 200
        try:
            main()
        except SystemExit:
            pass
        blade.post_admins.assert_called_once_with(
            names=["qa-admin"], admin=mock_body.return_value
        )
        assert module.exit_json.call_args[1]["changed"] is True

    def test_remote_user_static_conversion_path(
        self, mock_ansible_module, mock_get_system, mock_api_version
    ):
        module, blade = self._run(
            mock_ansible_module,
            mock_get_system,
            mock_api_version,
            "2.30",
            ad_user=True,
            authorization_model="static",
            management_access_policies=["readonly"],
        )
        blade.get_admins.return_value.status_code = 200
        blade.get_admins.return_value.items = [_remote_user()]
        blade.patch_admins.return_value.status_code = 200
        try:
            main()
        except SystemExit:
            pass
        blade.patch_admins.assert_called_once()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_absent_service_account_is_deleted(
        self, mock_ansible_module, mock_get_system, mock_api_version
    ):
        module, blade = self._run(
            mock_ansible_module,
            mock_get_system,
            mock_api_version,
            "2.30",
            state="absent",
        )
        blade.get_admins.return_value.status_code = 200
        blade.get_admins.return_value.items = [_user(admin_type="service-account")]
        blade.delete_admins.return_value.status_code = 200
        try:
            main()
        except SystemExit:
            pass
        blade.delete_admins.assert_called_once_with(names=["qa-admin"])
        assert module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_user.get_error_message")
    def test_read_error_fails_instead_of_creating(
        self, mock_gem, mock_ansible_module, mock_get_system, mock_api_version
    ):
        mock_gem.return_value = "Service unavailable."
        module, blade = self._run(
            mock_ansible_module, mock_get_system, mock_api_version, "2.30"
        )
        blade.get_admins.return_value.status_code = 503
        try:
            main()
        except SystemExit:
            pass
        module.fail_json.assert_called_once()
        assert "Service unavailable." in module.fail_json.call_args[1]["msg"]
        blade.post_admins.assert_not_called()
        module.exit_json.assert_not_called()

    @patch("plugins.modules.purefb_user.get_error_message")
    def test_read_error_fails_absent_instead_of_reporting_ok(
        self, mock_gem, mock_ansible_module, mock_get_system, mock_api_version
    ):
        mock_gem.return_value = "Service unavailable."
        module, blade = self._run(
            mock_ansible_module,
            mock_get_system,
            mock_api_version,
            "2.30",
            state="absent",
        )
        blade.get_admins.return_value.status_code = 500
        try:
            main()
        except SystemExit:
            pass
        module.fail_json.assert_called_once()
        blade.delete_admins.assert_not_called()
        module.exit_json.assert_not_called()

    @patch("plugins.modules.purefb_user.get_error_message")
    def test_absent_missing_admin_is_unchanged(
        self, mock_gem, mock_ansible_module, mock_get_system, mock_api_version
    ):
        mock_gem.return_value = "Admin does not exist."
        module, blade = self._run(
            mock_ansible_module,
            mock_get_system,
            mock_api_version,
            "2.30",
            state="absent",
        )
        blade.get_admins.return_value.status_code = 400
        try:
            main()
        except SystemExit:
            pass
        module.fail_json.assert_not_called()
        blade.delete_admins.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    def _assert_refused_before_connecting(self, module, blade, mock_get_system):
        module.fail_json.assert_called_once()
        mock_get_system.assert_not_called()
        assert blade.mock_calls == []
        module.exit_json.assert_not_called()
        return module.fail_json.call_args[1]["msg"]

    def test_realm_qualified_name_is_refused_before_connecting(
        self, mock_ansible_module, mock_get_system, mock_api_version
    ):
        module, blade = self._run(
            mock_ansible_module,
            mock_get_system,
            mock_api_version,
            "2.30",
            name="realm-a::svc",
            admin_type="service-account",
            management_access_policies=["realm-a-admins"],
        )
        try:
            main()
        except SystemExit:
            pass
        msg = self._assert_refused_before_connecting(module, blade, mock_get_system)
        assert "'realm-a::svc'" in msg
        assert "array-level" in msg
        assert "management_access_policies" in msg

    def test_realm_qualified_name_is_refused_in_check_mode(
        self, mock_ansible_module, mock_get_system, mock_api_version
    ):
        module, blade = self._run(
            mock_ansible_module,
            mock_get_system,
            mock_api_version,
            "2.30",
            name="realm-a::svc",
            admin_type="service-account",
            management_access_policies=["realm-a-admins"],
        )
        module.check_mode = True
        try:
            main()
        except SystemExit:
            pass
        msg = self._assert_refused_before_connecting(module, blade, mock_get_system)
        assert "array-level" in msg

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("ad_user", [False, True])
    @pytest.mark.parametrize(
        "name", ["realm-a::svc", "realm-a::", "::svc", "realm-a::svc\n"]
    )
    def test_realm_qualified_name_absent_is_unchanged_before_connecting(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_api_version,
        name,
        ad_user,
        check_mode,
    ):
        """No account has a realm-qualified name, so there is nothing to
        remove and the array is not asked. The account of the unqualified
        name stays, so the task says that the name it was given names no
        account."""
        module, blade = self._run(
            mock_ansible_module,
            mock_get_system,
            mock_api_version,
            "2.30",
            name=name,
            state="absent",
            ad_user=ad_user,
        )
        module.check_mode = check_mode
        try:
            main()
        except SystemExit:
            pass
        module.fail_json.assert_not_called()
        module.warn.assert_called_once_with(
            "name {0!r} is not the name of one account: user accounts are "
            "array-level objects and their names cannot be realm-qualified "
            "(realm::name). Nothing was removed.".format(name)
        )
        module.exit_json.assert_called_once_with(changed=False)
        mock_get_system.assert_not_called()
        assert blade.mock_calls == []

    def test_realm_qualified_remote_user_name_is_refused_before_connecting(
        self, mock_ansible_module, mock_get_system, mock_api_version
    ):
        module, blade = self._run(
            mock_ansible_module,
            mock_get_system,
            mock_api_version,
            "2.30",
            name="realm-a::ad-ops",
            ad_user=True,
            api=True,
        )
        try:
            main()
        except SystemExit:
            pass
        msg = self._assert_refused_before_connecting(module, blade, mock_get_system)
        assert "array-level" in msg

    def test_invalid_name_fails_before_connecting(
        self, mock_ansible_module, mock_get_system, mock_api_version
    ):
        module, blade = self._run(
            mock_ansible_module,
            mock_get_system,
            mock_api_version,
            "2.30",
            name="Qa_Admin",
        )
        try:
            main()
        except SystemExit:
            pass
        msg = self._assert_refused_before_connecting(module, blade, mock_get_system)
        assert "name must contain a minimum of 1 and a maximum of 32" in msg
        assert "array-level" not in msg

    @pytest.mark.parametrize(
        "name",
        ["qa-admin\n\n", "qa-admin\r\n", "qa-admin ", "\nqa-admin", "qa\nadmin"],
    )
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_name_with_other_white_space_fails_before_connecting(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_api_version,
        check_mode,
        name,
    ):
        module, blade = self._run(
            mock_ansible_module,
            mock_get_system,
            mock_api_version,
            "2.30",
            name=name,
        )
        module.check_mode = check_mode
        try:
            main()
        except SystemExit:
            pass
        msg = self._assert_refused_before_connecting(module, blade, mock_get_system)
        assert "name must contain a minimum of 1 and a maximum of 32" in msg

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_name_followed_by_a_line_break_reads_the_account(
        self, mock_ansible_module, mock_get_system, mock_api_version, check_mode
    ):
        """One line break at the end of the name is dropped: the account
        is read under its name and, with the values it has, unchanged."""
        module, blade = self._run(
            mock_ansible_module,
            mock_get_system,
            mock_api_version,
            "2.30",
            name="qa-admin\n",
            role="storage_admin",
        )
        module.check_mode = check_mode
        blade.get_admins.return_value.status_code = 200
        blade.get_admins.return_value.items = [_user()]
        try:
            main()
        except SystemExit:
            pass
        assert blade.mock_calls == [call.get_admins(names=["qa-admin"])]
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    @patch("plugins.modules.purefb_user.get_error_message")
    @patch("plugins.modules.purefb_user.new_admin_post")
    def test_name_followed_by_a_line_break_creates_the_account(
        self,
        mock_body,
        mock_gem,
        mock_ansible_module,
        mock_get_system,
        mock_api_version,
    ):
        mock_gem.return_value = "Admin does not exist."
        module, blade = self._run(
            mock_ansible_module,
            mock_get_system,
            mock_api_version,
            "2.30",
            name="qa-admin\n",
            admin_type="service-account",
        )
        blade.get_admins.return_value.status_code = 400
        blade.post_admins.return_value.status_code = 200
        try:
            main()
        except SystemExit:
            pass
        blade.get_admins.assert_called_once_with(names=["qa-admin"])
        blade.post_admins.assert_called_once_with(
            names=["qa-admin"], admin=mock_body.return_value
        )
        assert module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_user.get_error_message")
    def test_name_followed_by_a_line_break_in_a_failure_message(
        self, mock_gem, mock_ansible_module, mock_get_system, mock_api_version
    ):
        mock_gem.return_value = "Service unavailable."
        module, blade = self._run(
            mock_ansible_module,
            mock_get_system,
            mock_api_version,
            "2.30",
            name="qa-admin\n",
        )
        blade.get_admins.return_value.status_code = 503
        try:
            main()
        except SystemExit:
            pass
        module.fail_json.assert_called_once_with(
            msg="Failed to read admin qa-admin. Error: Service unavailable."
        )

    def test_name_followed_by_a_line_break_changes_the_role(
        self, mock_ansible_module, mock_get_system, mock_api_version
    ):
        module, blade = self._run(
            mock_ansible_module,
            mock_get_system,
            mock_api_version,
            "2.30",
            name="qa-admin\n",
            role="readonly",
        )
        blade.get_admins.return_value.status_code = 200
        blade.get_admins.return_value.items = [_user()]
        blade.patch_admins.return_value.status_code = 200
        try:
            main()
        except SystemExit:
            pass
        blade.patch_admins.assert_called_once()
        assert blade.patch_admins.call_args[1]["names"] == ["qa-admin"]
        assert module.exit_json.call_args[1]["changed"] is True

    def test_name_followed_by_a_line_break_changes_the_policies(
        self, mock_ansible_module, mock_get_system, mock_api_version
    ):
        module, blade = self._run(
            mock_ansible_module,
            mock_get_system,
            mock_api_version,
            "2.30",
            name="qa-admin\n",
            management_access_policies=["readonly"],
        )
        blade.get_admins.return_value.status_code = 200
        blade.get_admins.return_value.items = [_user()]
        blade.post_management_access_policies_admins.return_value.status_code = 200
        blade.delete_management_access_policies_admins.return_value.status_code = 200
        try:
            main()
        except SystemExit:
            pass
        blade.post_management_access_policies_admins.assert_called_once_with(
            member_names=["qa-admin"], policy_names=["readonly"]
        )
        blade.delete_management_access_policies_admins.assert_called_once_with(
            member_names=["qa-admin"], policy_names=["storage_admin"]
        )
        assert module.exit_json.call_args[1]["changed"] is True

    def test_name_followed_by_a_line_break_replaces_the_api_token(
        self, mock_ansible_module, mock_get_system, mock_api_version
    ):
        module, blade = self._run(
            mock_ansible_module,
            mock_get_system,
            mock_api_version,
            "2.30",
            name="qa-admin\n",
            api=True,
        )
        user = _user(admin_type="service-account")
        user.api_token = Mock(created_at=1700000000000, expires_at=None)
        blade.get_admins.return_value.status_code = 200
        blade.get_admins.return_value.items = [user]
        blade.delete_admins_api_tokens.return_value.status_code = 200
        blade.post_admins_api_tokens.return_value = _token_response(200, "T-1")
        try:
            main()
        except SystemExit:
            pass
        blade.delete_admins_api_tokens.assert_called_once_with(admin_names=["qa-admin"])
        blade.post_admins_api_tokens.assert_called_once()
        assert blade.post_admins_api_tokens.call_args[1]["admin_names"] == ["qa-admin"]
        assert module.exit_json.call_args[1] == {"changed": True, "user_info": "T-1"}

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_name_followed_by_a_line_break_deletes_the_account(
        self, mock_ansible_module, mock_get_system, mock_api_version, check_mode
    ):
        module, blade = self._run(
            mock_ansible_module,
            mock_get_system,
            mock_api_version,
            "2.30",
            name="qa-admin\n",
            state="absent",
        )
        module.check_mode = check_mode
        blade.get_admins.return_value.status_code = 200
        blade.get_admins.return_value.items = [_user()]
        blade.delete_admins.return_value.status_code = 200
        try:
            main()
        except SystemExit:
            pass
        blade.get_admins.assert_called_once_with(names=["qa-admin"])
        if check_mode:
            blade.delete_admins.assert_not_called()
        else:
            blade.delete_admins.assert_called_once_with(names=["qa-admin"])
        assert module.exit_json.call_args[1]["changed"] is True

    def test_remote_user_name_followed_by_a_line_break(
        self, mock_ansible_module, mock_get_system, mock_api_version
    ):
        module, blade = self._run(
            mock_ansible_module,
            mock_get_system,
            mock_api_version,
            "2.30",
            name="qa-admin\n",
            ad_user=True,
            state="absent",
        )
        blade.get_admins.return_value.status_code = 200
        blade.get_admins.return_value.items = [_remote_user(token=True)]
        blade.get_admins_cache.return_value = _answer(200, [_cache_entry()])
        blade.delete_admins_api_tokens.return_value.status_code = 200
        blade.delete_admins_cache.return_value.status_code = 200
        try:
            main()
        except SystemExit:
            pass
        blade.get_admins_cache.assert_called_once_with(names=["qa-admin"])
        blade.delete_admins_api_tokens.assert_called_once_with(admin_names=["qa-admin"])
        blade.delete_admins_cache.assert_called_once_with(names=["qa-admin"])
        blade.delete_admins.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    @pytest.mark.parametrize(
        "params,warning",
        [
            ({"role": "readonly"}, "Role for 'pureuser' cannot be modified."),
            (
                {"management_access_policies": ["readonly"]},
                "Management access policies for 'pureuser' cannot be modified.",
            ),
        ],
    )
    def test_pureuser_followed_by_a_line_break_is_pureuser(
        self, mock_ansible_module, mock_get_system, mock_api_version, params, warning
    ):
        """The fixed role and policies of pureuser are decided by its name:
        with the line break dropped the request ends in the warning and no
        change is sent."""
        module, blade = self._run(
            mock_ansible_module,
            mock_get_system,
            mock_api_version,
            "2.30",
            name="pureuser\n",
            **params
        )
        blade.get_admins.return_value.status_code = 200
        blade.get_admins.return_value.items = [_user(role="array_admin")]
        try:
            main()
        except SystemExit:
            pass
        assert blade.mock_calls == [call.get_admins(names=["pureuser"])]
        module.warn.assert_called_once_with(warning)
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    def test_name_is_checked_before_the_other_options(
        self, mock_ansible_module, mock_get_system, mock_api_version
    ):
        module, blade = self._run(
            mock_ansible_module,
            mock_get_system,
            mock_api_version,
            "2.30",
            name="realm-a::svc",
            admin_type="service-account",
            password="secret",
        )
        try:
            main()
        except SystemExit:
            pass
        msg = self._assert_refused_before_connecting(module, blade, mock_get_system)
        assert "array-level" in msg

    @patch("plugins.modules.purefb_user.get_error_message")
    @patch("plugins.modules.purefb_user.ReferenceWritable")
    @patch("plugins.modules.purefb_user.AdminPost")
    def test_creates_a_realm_administrator_service_account(
        self,
        mock_post,
        mock_ref,
        mock_gem,
        mock_ansible_module,
        mock_get_system,
        mock_api_version,
    ):
        mock_gem.return_value = "Admin does not exist."
        module, blade = self._run(
            mock_ansible_module,
            mock_get_system,
            mock_api_version,
            "2.30",
            name="realm-a-svc",
            admin_type="service-account",
            management_access_policies=["realm-a-admins"],
        )
        blade.get_admins.return_value.status_code = 400
        blade.post_admins.return_value.status_code = 200
        try:
            main()
        except SystemExit:
            pass
        module.fail_json.assert_not_called()
        blade.get_admins.assert_called_once_with(names=["realm-a-svc"])
        mock_ref.assert_called_once_with(name="realm-a-admins")
        blade.post_admins.assert_called_once_with(
            names=["realm-a-svc"], admin=mock_post.return_value
        )
        assert module.exit_json.call_args[1]["changed"] is True

    def test_realm_administrator_service_account_rerun_is_unchanged(
        self, mock_ansible_module, mock_get_system, mock_api_version
    ):
        module, blade = self._run(
            mock_ansible_module,
            mock_get_system,
            mock_api_version,
            "2.30",
            name="realm-a-svc",
            admin_type="service-account",
            management_access_policies=["realm-a-admins"],
        )
        blade.get_admins.return_value.status_code = 200
        blade.get_admins.return_value.items = [
            _user(role=None, policies=["realm-a-admins"], admin_type="service-account")
        ]
        try:
            main()
        except SystemExit:
            pass
        module.fail_json.assert_not_called()
        blade.post_admins.assert_not_called()
        assert _policy_calls(blade) == []
        assert module.exit_json.call_args[1]["changed"] is False


MODULE = "plugins.modules.purefb_user"
NO_ADMIN = "Admin does not exist."
NO_CACHE_ENTRY = "Unable to find specified user."
# One name with a comma before or after it: a task that removes takes it for
# that name, a task that creates refuses it
STRAY_COMMA_NAMES = ["qa-admin,", ",qa-admin"]
NO_NAMES = [
    "qa-admin,other-admin",
    "qa-admin*",
    "qa-*",
    "*",
    "",
    "  ",
    "qa\nadmin",
]
# Names that the rule for the name of a new account refuses
OTHER_NAMES = ["Other_Admin", "other.admin", "other admin", "-other", "a" * 33]


def _array(admins=(), cache=(), cache_refusal=None):
    """A stand-in array that reads names the way the array does.

    GET admins takes a comma as a separator of names and ``*`` as a pattern,
    without regard to letter case and to blanks around a name. GET
    admins/cache answers a local account with an empty list and a name it
    has no entry for with a 400.
    """
    stored = dict((admin.name.lower(), admin) for admin in admins)
    cached = dict((entry.name.lower(), entry) for entry in cache)

    def get_admins(names):
        found = []
        for name in names:
            for part in name.split(","):
                part = part.strip().lower()
                if not part:
                    continue
                hits = [
                    admin
                    for key, admin in stored.items()
                    if fnmatch.fnmatchcase(key, part)
                ]
                if not hits:
                    return _answer(400, message=NO_ADMIN)
                found.extend(hits)
        if not found:
            return _answer(400, message="Missing or invalid parameter.")
        return _answer(200, found)

    def get_admins_cache(names):
        if cache_refusal:
            return _answer(400, message=cache_refusal)
        key = names[0].strip().lower()
        if key in cached:
            return _answer(200, [cached[key]])
        if key in stored and stored[key].is_local:
            return _answer(200, [])
        return _answer(400, message=NO_CACHE_ENTRY)

    blade = Mock()
    blade.get_admins.side_effect = get_admins
    blade.get_admins_cache.side_effect = get_admins_cache
    for method in (
        "delete_admins",
        "delete_admins_cache",
        "delete_admins_api_tokens",
        "patch_admins",
    ):
        getattr(blade, method).return_value = _answer(200)
    return blade


def _task(blade, check_mode=False, api_version="2.30", **params):
    """Run main() for one task and return the module and the login stand-in"""
    module = _module(**params)
    module.check_mode = check_mode
    with patch(MODULE + ".AnsibleModule", return_value=module), patch(
        MODULE + ".get_system", return_value=blade
    ) as get_system, patch(
        MODULE + ".get_rest_api_version", return_value=api_version
    ), patch(
        MODULE + ".LooseVersion", _Version
    ), patch(
        MODULE + ".get_error_message", _error_message
    ), patch(
        MODULE + ".AdminPatch", side_effect=lambda **kwargs: kwargs
    ):
        try:
            main()
        except SystemExit:
            pass
    return module, get_system


def _writes(blade):
    """The requests of the task that change something on the array"""
    return [
        entry
        for entry in blade.mock_calls
        if entry[0].startswith(("post_", "patch_", "delete_"))
    ]


class TestRemovalNamesOneAccount:
    """state=absent removes the account the task names, and no other, and
    reports an account that is not there as absent"""

    def test_module_runs_with_the_name_helpers_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        for helper in ("absent_unless_one_object_name", "one_object_name"):
            assert getattr(sys.modules[MODULE], helper) is getattr(real_common, helper)

    @pytest.mark.parametrize("ad_user", [False, True])
    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", NO_NAMES)
    def test_name_of_no_account_ends_the_removal_unchanged(
        self, name, check_mode, ad_user
    ):
        blade = _array(
            admins=[_user(), _user(name="other-admin")], cache=[_cache_entry()]
        )
        module, get_system = _task(
            blade, check_mode=check_mode, state="absent", name=name, ad_user=ad_user
        )
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once()
        warning = module.warn.call_args[0][0]
        assert warning.startswith(
            "name {0!r} is not the name of one object: ".format(name)
        )
        assert warning.endswith("Nothing was removed.")
        get_system.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("name", NO_NAMES + STRAY_COMMA_NAMES + OTHER_NAMES)
    def test_only_a_removing_task_is_settled_by_its_name(self, name):
        blade = _array(admins=[_user()])
        module, get_system = _task(blade, check_mode=True, name=name)
        module.warn.assert_not_called()
        module.fail_json.assert_called_once()
        assert "name must contain a minimum of 1 and a maximum of 32" in (
            module.fail_json.call_args[1]["msg"]
        )
        get_system.assert_not_called()

    @pytest.mark.parametrize("ad_user", [False, True])
    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", OTHER_NAMES + ["other-admin"])
    def test_account_the_array_does_not_have_is_absent_whatever_its_name(
        self, name, check_mode, ad_user
    ):
        blade = _array(admins=[_user()])
        module, get_system = _task(
            blade, check_mode=check_mode, state="absent", name=name, ad_user=ad_user
        )
        expected = [call.get_admins(names=[name])]
        if ad_user:
            expected.append(call.get_admins_cache(names=[name]))
        assert blade.mock_calls == expected
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "name",
        [
            " qa-admin ",
            "QA-ADMIN",
            "Qa-Admin\n",
            "qa-admin\n\n",
            "qa-admin\r\n",
            "\nqa-admin",
        ],
    )
    def test_local_account_is_deleted_under_the_name_the_array_returned(
        self, name, check_mode
    ):
        blade = _array(admins=[_user(), _user(name="other-admin")])
        module, get_system = _task(
            blade, check_mode=check_mode, state="absent", name=name
        )
        expected = [call.get_admins(names=[name.strip()])]
        if not check_mode:
            expected.append(call.delete_admins(names=["qa-admin"]))
        assert blade.mock_calls == expected
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("exists", [True, False])
    @pytest.mark.parametrize(
        "params,api_version",
        [
            ({"public_key": PEM_KEY}, "2.30"),
            ({"public_key": "\n".join([RSA_KEY, OTHER_RSA_KEY, ED25519_KEY])}, "2.30"),
            ({"authorization_model": "static"}, "2.30"),
            ({"management_access_policies": []}, "2.30"),
            ({"admin_type": "service-account", "password": "secret"}, "2.30"),
            ({"management_access_policies": ["readonly"]}, "2.18"),
            ({"authorization_model": "dynamic"}, "2.23"),
            ({"admin_type": "service-account"}, "2.25"),
            ({"api": True, "timeout": "soon"}, "2.30"),
        ],
    )
    def test_removal_looks_at_no_option_of_an_account(
        self, params, api_version, exists, check_mode
    ):
        blade = _array(admins=[_user()] if exists else [])
        module, get_system = _task(
            blade,
            check_mode=check_mode,
            api_version=api_version,
            state="absent",
            **params
        )
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=exists)
        if exists and not check_mode:
            assert _writes(blade) == [call.delete_admins(names=["qa-admin"])]
        else:
            assert _writes(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_array_too_old_for_the_module_still_fails_a_removal(self, check_mode):
        blade = _array(admins=[_user()])
        module, get_system = _task(
            blade, check_mode=check_mode, api_version="2.14", state="absent"
        )
        module.fail_json.assert_called_once_with(
            msg="Purity//FB must be upgraded to support managing local users."
        )
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_refused_delete_fails_under_the_stored_name(self, check_mode):
        blade = _array(admins=[_user(name="pureuser")])
        blade.delete_admins.return_value = _answer(400, message=NOT_PERMITTED)
        module, get_system = _task(
            blade, check_mode=check_mode, state="absent", name="PUREUSER"
        )
        if check_mode:
            module.exit_json.assert_called_once_with(changed=True)
        else:
            module.fail_json.assert_called_once_with(
                msg="User Account pureuser deletion failed. Error: " + NOT_PERMITTED
            )


class TestRemovalOfARemoteUser:
    """state=absent of a remote user deletes what the user has of an API
    token, a public key and a cached entry, and reads what is there first"""

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("empty_list", [False, True])
    def test_user_without_an_entry_is_unchanged(self, empty_list, check_mode):
        """The array answers a name it has no cached entry for with a 400,
        or with an empty list: both mean that nothing is cached."""
        blade = _array()
        if empty_list:
            blade.get_admins_cache.side_effect = None
            blade.get_admins_cache.return_value = _answer(200, [])
        module, get_system = _task(
            blade,
            check_mode=check_mode,
            state="absent",
            ad_user=True,
            name="other-admin",
        )
        assert blade.mock_calls == [
            call.get_admins(names=["other-admin"]),
            call.get_admins_cache(names=["other-admin"]),
        ]
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_cached_entry_alone_is_deleted_under_its_stored_name(self, check_mode):
        blade = _array(cache=[_cache_entry(name="AD-Ops")])
        module, get_system = _task(
            blade, check_mode=check_mode, state="absent", ad_user=True, name="ad-ops"
        )
        expected = [
            call.get_admins(names=["ad-ops"]),
            call.get_admins_cache(names=["ad-ops"]),
        ]
        if not check_mode:
            expected.append(call.delete_admins_cache(names=["AD-Ops"]))
        assert blade.mock_calls == expected
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("ad_user", [True, False])
    def test_token_key_and_entry_are_deleted_under_the_stored_name(
        self, ad_user, check_mode
    ):
        user = _remote_user(token=True, name="AD-Ops")
        user.public_key = RSA_KEY
        blade = _array(admins=[user], cache=[_cache_entry(name="AD-Ops")])
        module, get_system = _task(
            blade,
            check_mode=check_mode,
            state="absent",
            ad_user=ad_user,
            name=" ad-ops ",
        )
        expected = [
            call.get_admins(names=["ad-ops"]),
            call.get_admins_cache(names=["AD-Ops"]),
        ]
        if not check_mode:
            expected += [
                call.delete_admins_api_tokens(admin_names=["AD-Ops"]),
                call.patch_admins(names=["AD-Ops"], admin={"public_key": ""}),
                call.delete_admins_cache(names=["AD-Ops"]),
            ]
        assert blade.mock_calls == expected
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_user_with_nothing_to_delete_is_unchanged(self, check_mode):
        blade = _array(admins=[_remote_user(authorization_model="static")])
        module, get_system = _task(
            blade, check_mode=check_mode, state="absent", ad_user=True
        )
        assert blade.mock_calls == [
            call.get_admins(names=["qa-admin"]),
            call.get_admins_cache(names=["qa-admin"]),
        ]
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_token_alone_is_deleted_and_no_entry_delete_is_sent(self, check_mode):
        blade = _array(admins=[_remote_user(token=True)])
        module, get_system = _task(
            blade, check_mode=check_mode, state="absent", ad_user=True
        )
        expected = []
        if not check_mode:
            expected = [call.delete_admins_api_tokens(admin_names=["qa-admin"])]
        assert _writes(blade) == expected
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("exists", [True, False])
    def test_refused_read_of_the_entry_fails_before_any_write(self, exists, check_mode):
        blade = _array(
            admins=[_remote_user(token=True)] if exists else [],
            cache_refusal=NOT_PERMITTED,
        )
        module, get_system = _task(
            blade, check_mode=check_mode, state="absent", ad_user=True
        )
        module.fail_json.assert_called_once_with(
            msg="Failed to read the admin cache entry of qa-admin. "
            "Error: " + NOT_PERMITTED
        )
        assert _writes(blade) == []
        module.exit_json.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("exists", [True, False])
    @pytest.mark.parametrize(
        "refusal",
        [
            "Unable to find the directory service.",
            "Unable to reach the directory service.",
            "Services are restarting.",
        ],
    )
    def test_only_the_answer_for_a_missing_entry_reads_as_no_entry(
        self, refusal, exists, check_mode
    ):
        """An answer that is worded like the one for a missing entry, but
        is about something else, is a refused read."""
        blade = _array(
            admins=[_remote_user(token=True)] if exists else [],
            cache_refusal=refusal,
        )
        module, get_system = _task(
            blade, check_mode=check_mode, state="absent", ad_user=True
        )
        module.fail_json.assert_called_once_with(
            msg="Failed to read the admin cache entry of qa-admin. Error: " + refusal
        )
        assert _writes(blade) == []
        module.exit_json.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "answer", ["Unable to find specified user.", "Admin does not exist."]
    )
    def test_answer_for_a_missing_entry_in_either_wording_is_no_entry(
        self, answer, check_mode
    ):
        blade = _array(admins=[_remote_user()], cache_refusal=answer)
        module, get_system = _task(
            blade, check_mode=check_mode, state="absent", ad_user=True
        )
        module.fail_json.assert_not_called()
        assert _writes(blade) == []
        module.exit_json.assert_called_once_with(changed=False)

    def test_refused_delete_of_the_entry_fails(self):
        blade = _array(admins=[_remote_user()], cache=[_cache_entry()])
        blade.delete_admins_cache.return_value = _answer(400, message=NOT_PERMITTED)
        module, get_system = _task(blade, state="absent", ad_user=True)
        module.fail_json.assert_called_once_with(
            msg="Admin Cache deleteion failed for AD user qa-admin. "
            "Error: " + NOT_PERMITTED
        )
        module.exit_json.assert_not_called()


ONE_POLICY_ENTRY = (
    "management_access_policies entry {0} must be the name of one management "
    "access policy: the array reads * as a pattern."
)
STATIC_REMOTE = {"ad_user": True, "authorization_model": "static"}
# The tasks that send their management access policies to the array
POLICY_TASKS = [
    ("existing local user", {}, "local"),
    (
        "existing local user with a new password",
        {"password": "a-password", "old_password": "an-old-password"},
        "local",
    ),
    ("existing local user with a new token", {"api": True}, "local"),
    ("new local user", {"password": "a-password"}, None),
    ("new service account", {"admin_type": "service-account"}, None),
    ("existing service account", {"admin_type": "service-account"}, "service"),
    ("remote user made static", STATIC_REMOTE, "dynamic"),
    ("remote user the array does not know yet", STATIC_REMOTE, None),
    ("static remote user", STATIC_REMOTE, "static"),
]
PUREUSER_WARNING = "Management access policies for 'pureuser' cannot be modified."
NO_TOKEN = "No API token created"
# The tasks that do not send their policies: the account, the options, the
# requests after the read of the account, the result and the warnings
UNSENT_POLICY_TASKS = [
    (
        "pureuser",
        {"name": "pureuser"},
        "pureuser",
        [],
        {"changed": False, "user_info": NO_TOKEN},
        [PUREUSER_WARNING],
    ),
    (
        "pureuser with a new password",
        {
            "name": "pureuser",
            "password": "a-password",
            "old_password": "an-old-password",
        },
        "pureuser",
        [
            call.patch_admins(
                names=["pureuser"],
                admin={"password": "a-password", "old_password": "an-old-password"},
            )
        ],
        {"changed": True, "user_info": NO_TOKEN},
        [PUREUSER_WARNING],
    ),
    (
        "existing local user given a password without the old one",
        {"password": "a-password"},
        "local",
        [],
        {"changed": False, "user_info": NO_TOKEN},
        [],
    ),
    (
        "existing service account addressed as a remote user",
        STATIC_REMOTE,
        "service",
        [],
        {"changed": False},
        [],
    ),
    (
        "local user addressed as a remote user",
        STATIC_REMOTE,
        "local",
        [],
        {"changed": False},
        [],
    ),
    (
        "remote user given a password without the old one",
        {"password": "a-password"},
        "dynamic",
        [],
        {"changed": False, "user_info": NO_TOKEN},
        [],
    ),
]


def _policy_array(kind):
    """A stand-in array that holds the account of a POLICY_TASKS entry and
    accepts every attach and detach"""
    admins = {
        None: [],
        "local": [_user(role="readonly")],
        "service": [_user(role="readonly", admin_type="service-account")],
        "dynamic": [_remote_user(policies=["readonly"])],
        "static": [_remote_user(policies=["readonly"], authorization_model="static")],
        "pureuser": [_user(role="array_admin", name="pureuser")],
    }[kind]
    blade = _array(admins=admins)
    for method in (
        "post_admins",
        "post_management_access_policies_admins",
        "delete_management_access_policies_admins",
    ):
        getattr(blade, method).return_value = _answer(200)
    return blade


class TestPoliciesNameOnePolicyEach:
    """state=present gives an account the management access policies the
    task names: an entry with a * names none and is never sent"""

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "policies, refused",
        [
            (["*"], "*"),
            (["read*"], "read*"),
            (["readonly", "*admin"], "*admin"),
            ([" * "], " * "),
            (["ops_admin,*"], "ops_admin,*"),
        ],
    )
    @pytest.mark.parametrize(
        "label, params, kind", POLICY_TASKS, ids=[task[0] for task in POLICY_TASKS]
    )
    def test_pattern_in_policies_fails_the_task_before_its_first_write(
        self, label, params, kind, policies, refused, check_mode
    ):
        """The account is read and nothing else is sent: no password, token
        or policy request goes before the refusal"""
        blade = _policy_array(kind)

        module, get_system = _task(
            blade, check_mode=check_mode, management_access_policies=policies, **params
        )

        module.fail_json.assert_called_once_with(msg=ONE_POLICY_ENTRY.format(refused))
        module.exit_json.assert_not_called()
        module.warn.assert_not_called()
        assert blade.mock_calls == [call.get_admins(names=["qa-admin"])]

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("policies", [["*"], ["read*"], ["readonly", "*admin"]])
    @pytest.mark.parametrize(
        "label, params, kind, sent, result, warnings",
        UNSENT_POLICY_TASKS,
        ids=[task[0] for task in UNSENT_POLICY_TASKS],
    )
    def test_task_that_does_not_send_its_policies_ends_as_before(
        self, label, params, kind, sent, result, warnings, policies, check_mode
    ):
        """The entry is not used by these tasks, so it does not fail them"""
        blade = _policy_array(kind)

        module, get_system = _task(
            blade, check_mode=check_mode, management_access_policies=policies, **params
        )

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(**result)
        assert [entry[1][0] for entry in module.warn.mock_calls] == warnings
        name = params.get("name", "qa-admin")
        assert blade.mock_calls == [call.get_admins(names=[name])] + (
            [] if check_mode else sent
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_remote_user_addressed_as_a_local_one_keeps_its_message(self, check_mode):
        blade = _policy_array("dynamic")

        module, get_system = _task(
            blade, check_mode=check_mode, management_access_policies=["*"]
        )

        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg="User qa-admin is a remote user; use ad_user true with "
            "authorization_model static to manage its policies"
        )
        assert _writes(blade) == []

    def test_refuse_policy_pattern_names_the_first_entry_with_a_pattern(self):
        module = _module(management_access_policies=["readonly", "r*", "*"])
        assert _fails(refuse_policy_pattern, module) == ONE_POLICY_ENTRY.format("r*")

    @pytest.mark.parametrize(
        "policies", [None, [], ["readonly"], ["readonly,ops_admin", " Readonly "]]
    )
    def test_refuse_policy_pattern_passes_names(self, policies):
        module = _module(management_access_policies=policies)
        assert _fails(refuse_policy_pattern, module) is None

    def test_validate_account_params_does_not_look_for_a_pattern(self):
        """A pattern is settled where the policies are sent, not before the
        array is contacted"""
        module = _module(management_access_policies=["readonly", "r*"])
        assert _fails(validate_account_params, module) is None

    @pytest.mark.parametrize("policies", [["readonly"], ["tenant-a-ops", "Readonly"]])
    def test_validate_account_params_passes_names(self, policies):
        module = _module(management_access_policies=policies)
        assert _fails(validate_account_params, module) is None

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_removal_does_not_look_at_the_policies(self, check_mode):
        blade = _policy_array("local")

        module, get_system = _task(
            blade,
            check_mode=check_mode,
            state="absent",
            management_access_policies=["*"],
        )

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        assert [entry[0] for entry in _writes(blade)] == (
            [] if check_mode else ["delete_admins"]
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_named_policies_are_attached_and_detached_as_before(self, check_mode):
        blade = _policy_array("local")

        module, get_system = _task(
            blade,
            check_mode=check_mode,
            management_access_policies=["ops_admin", "Tenant-A-Ops"],
        )

        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True
        if check_mode:
            assert _writes(blade) == []
        else:
            assert _writes(blade) == [
                call.post_management_access_policies_admins(
                    member_names=["qa-admin"],
                    policy_names=["Tenant-A-Ops", "ops_admin"],
                ),
                call.delete_management_access_policies_admins(
                    member_names=["qa-admin"], policy_names=["readonly"]
                ),
            ]

    def test_comma_in_an_entry_is_sent_as_the_task_gives_it(self):
        blade = _policy_array("local")

        module, get_system = _task(
            blade, management_access_policies=["readonly,ops_admin"]
        )

        module.fail_json.assert_not_called()
        blade.post_management_access_policies_admins.assert_called_once_with(
            member_names=["qa-admin"], policy_names=["readonly,ops_admin"]
        )


class TestSecretOptions:
    """The options that hold a secret are kept out of logs and results"""

    def test_secret_options_are_not_logged(self):
        module = _module(state="absent", name="")
        with patch(MODULE + ".purefb_argument_spec", return_value={}), patch(
            MODULE + ".AnsibleModule", return_value=module
        ) as ansible_module, patch(MODULE + ".get_system") as get_system:
            try:
                main()
            except SystemExit:
                pass
        get_system.assert_not_called()
        spec = ansible_module.call_args[0][0]
        not_logged = sorted(option for option, rule in spec.items() if "no_log" in rule)
        assert not_logged == ["old_password", "password", "public_key"]
        for option in not_logged:
            assert spec[option]["no_log"] is True

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_refusal_of_a_pattern_shows_no_secret(self, check_mode):
        blade = _policy_array("local")

        module, get_system = _task(
            blade,
            check_mode=check_mode,
            password="a-password",
            old_password="an-old-password",
            management_access_policies=["*"],
        )

        message = module.fail_json.call_args[1]["msg"]
        assert "a-password" not in message
        assert "an-old-password" not in message
        module.warn.assert_not_called()
        assert _writes(blade) == []
