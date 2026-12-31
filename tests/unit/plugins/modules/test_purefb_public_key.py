# Copyright: (c) 2026, Everpure Ansible Team <pure-ansible-team@everpuredata.com>
# GNU General Public License v3.0+ (see COPYING.GPLv3 or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Unit tests for purefb_public_key module."""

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

from plugins.modules.purefb_public_key import (
    main,
    _key_material,
    get_key,
    get_uses,
    key_facts,
)

MODULE = "plugins.modules.purefb_public_key"

# One throw-away ed25519 key in both formats the array accepts
OPENSSH_KEY = (
    "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIMnh9Xz7yvwyQpkfzqieUtBdemUGSmOoxdt+s0Onq/sM "
    "unit-test"
)
PEM_KEY = (
    "-----BEGIN PUBLIC KEY-----\n"
    "MCowBQYDK2VwAyEAyeH1fPvK/DJCmR/OqJ5S0F16ZQZKY6jF236zQ6er+ww=\n"
    "-----END PUBLIC KEY-----"
)
OTHER_KEY = (
    "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
)


def _base_params(**overrides):
    params = {
        "name": "ca-signer",
        "state": "present",
        "public_key": None,
        "force": False,
    }
    params.update(overrides)
    return params


NOT_FOUND = "Public key does not exist."


def _response(status_code=200, items=None, message=None):
    response = Mock()
    response.status_code = status_code
    response.items = items if items is not None else []
    response.errors = []
    if message is not None:
        error = Mock(spec=["message"])
        error.message = message
        response.errors = [error]
    return response


def _absent():
    """The array's answer for a key that does not exist: a 400, not an empty list"""
    return _response(400, message=NOT_FOUND)


def _error_message(response, default="Unknown error"):
    """Stand-in for module_utils.common.get_error_message, which the preamble mocks"""
    errors = getattr(response, "errors", None) or []
    return errors[0].message if errors else default


def _key(name="ca-signer", public_key=OPENSSH_KEY, algorithm="ed25519", key_size=256):
    key = Mock(spec=["name", "public_key", "algorithm", "key_size"])
    key.name = name
    key.public_key = public_key
    key.algorithm = algorithm
    key.key_size = key_size
    return key


def _use(
    name="ca-policy",
    resource_type="ssh-certificate-authority-policies",
    key="ca-signer",
):
    """One use of a public key: ``key`` is used by the object ``name``"""
    ref = Mock(spec=["name", "resource_type"])
    ref.name = name
    ref.resource_type = resource_type
    use = Mock(spec=["name", "use"])
    use.name = key
    use.use = ref
    return use


def _array(keys=("ca-signer", "ca-signer-2"), uses=()):
    """A stand-in array that reads names the way the array does.

    A read takes a comma as a separator of names and ``*`` as a pattern,
    without regard to letter case and to blanks around a name, and answers
    with every key that matches. A list with a name that matches nothing is
    answered with a 400.
    """
    stored = [_key(name=name) for name in keys]

    def matches(names):
        found = []
        for name in names:
            for part in name.split(","):
                part = part.strip().lower()
                if not part:
                    continue
                hits = [key for key in stored if fnmatch.fnmatchcase(key.name, part)]
                if not hits:
                    return None
                found.extend(hits)
        return found or None

    def get_public_keys(names):
        found = matches(names)
        if found is None:
            return _absent()
        return _response(items=found)

    def get_public_keys_uses(names):
        found = matches(names)
        if found is None:
            return _absent()
        wanted = [key.name for key in found]
        return _response(items=[use for use in uses if use.name in wanted])

    blade = Mock()
    blade.get_versions.return_value.items = ["2.14", "2.30"]
    blade.get_public_keys.side_effect = get_public_keys
    blade.get_public_keys_uses.side_effect = get_public_keys_uses
    blade.delete_public_keys.return_value = _response()
    blade.delete_ssh_certificate_authority_policies.return_value = _response()
    return blade


def _module(params, check_mode=False):
    module = Mock()
    module.params = params
    module.check_mode = check_mode
    module.exit_json = Mock(side_effect=SystemExit)
    module.fail_json = Mock(side_effect=SystemExit)
    return module


def _blade(get_response, versions=None):
    blade = Mock()
    blade.get_versions.return_value.items = versions or ["2.14", "2.30"]
    blade.get_public_keys.return_value = get_response
    blade.get_public_keys_uses.return_value = _response()
    blade.post_public_keys.return_value = _response(items=[_key()])
    blade.delete_public_keys.return_value = _response()
    blade.delete_ssh_certificate_authority_policies.return_value = _response()
    return blade


def _run_main(module, blade, mock_ansible_module, mock_get_system, mock_loose_version):
    mock_ansible_module.return_value = module
    mock_get_system.return_value = blade
    mock_loose_version.return_value.__gt__ = Mock(return_value=False)
    try:
        main()
    except SystemExit:
        pass


class TestKeyMaterial:
    """_key_material canonicalises keys for comparison"""

    def test_openssh_comment_and_whitespace_do_not_count_without_cryptography(self):
        with patch(MODULE + ".HAS_CRYPTOGRAPHY", False):
            assert _key_material("  " + OPENSSH_KEY + "\n") == _key_material(
                OPENSSH_KEY.rsplit(" ", 1)[0]
            )
            assert _key_material(OPENSSH_KEY) != _key_material(OTHER_KEY)

    def test_pem_text_is_compared_stripped_without_cryptography(self):
        with patch(MODULE + ".HAS_CRYPTOGRAPHY", False):
            assert _key_material(PEM_KEY + "\n\n") == _key_material(PEM_KEY)
            # formats differ, so without a parser the texts differ
            assert _key_material(PEM_KEY) != _key_material(OPENSSH_KEY)
            assert _key_material(None) == ""

    def test_same_key_in_openssh_and_pem_form_is_equal_with_cryptography(self):
        pytest.importorskip("cryptography")
        assert _key_material(OPENSSH_KEY) == _key_material(PEM_KEY)
        assert _key_material(OPENSSH_KEY) != _key_material(OTHER_KEY)

    def test_unparseable_text_falls_back_to_text_compare_with_cryptography(self):
        pytest.importorskip("cryptography")
        assert _key_material(" garbage \n") == "garbage"
        assert _key_material("garbage") != _key_material(OPENSSH_KEY)


@patch(MODULE + ".get_error_message", _error_message)
class TestHelpers:
    """get_key, get_uses and key_facts"""

    def test_get_key_returns_item(self):
        module = _module(_base_params())
        key = _key()
        blade = Mock()
        blade.get_public_keys.return_value = _response(items=[key])
        assert get_key(module, blade) is key
        blade.get_public_keys.assert_called_once_with(names=["ca-signer"])

    def test_get_key_treats_does_not_exist_as_absent(self):
        module = _module(_base_params())
        blade = Mock()
        blade.get_public_keys.return_value = _absent()
        assert get_key(module, blade) is None
        module.fail_json.assert_not_called()

    def test_get_key_fails_on_other_400(self):
        # only the not-found 400 reads as absent; a bad request must not
        module = _module(_base_params())
        blade = Mock()
        blade.get_public_keys.return_value = _response(
            400, message="Syntax error in query."
        )
        with pytest.raises(SystemExit):
            get_key(module, blade)
        msg = module.fail_json.call_args[1]["msg"]
        assert "Failed to read public key ca-signer" in msg
        assert "Syntax error in query." in msg

    def test_get_key_fails_on_other_errors(self):
        module = _module(_base_params())
        blade = Mock()
        blade.get_public_keys.return_value = _response(500)
        with pytest.raises(SystemExit):
            get_key(module, blade)
        assert (
            "Failed to read public key ca-signer"
            in module.fail_json.call_args[1]["msg"]
        )

    def test_get_uses_maps_references(self):
        module = _module(_base_params())
        blade = Mock()
        blade.get_public_keys_uses.return_value = _response(items=[_use()])
        assert get_uses(module, blade) == [
            {"name": "ca-policy", "resource_type": "ssh-certificate-authority-policies"}
        ]
        blade.get_public_keys_uses.assert_called_once_with(names=["ca-signer"])

    def test_get_uses_fails_on_error(self):
        module = _module(_base_params())
        blade = Mock()
        blade.get_public_keys_uses.return_value = _response(400)
        with pytest.raises(SystemExit):
            get_uses(module, blade)
        assert "Failed to read the uses" in module.fail_json.call_args[1]["msg"]

    def test_key_facts(self):
        assert key_facts(_key(), []) == {
            "name": "ca-signer",
            "algorithm": "ed25519",
            "key_size": 256,
            "uses": [],
        }


@patch(MODULE + ".get_error_message", _error_message)
@patch(MODULE + ".LooseVersion")
@patch(MODULE + ".get_system")
@patch(MODULE + ".AnsibleModule")
@patch(MODULE + ".HAS_PYPURECLIENT", True)
class TestMain:
    """main() flows"""

    def test_version_gate_blocks_before_any_read(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module(_base_params(public_key=OPENSSH_KEY))
        blade = _blade(_absent(), versions=["2.13"])
        mock_ansible_module.return_value = module
        mock_get_system.return_value = blade
        mock_loose_version.return_value.__gt__ = Mock(return_value=True)
        try:
            main()
        except SystemExit:
            pass
        module.fail_json.assert_called_once()
        assert "Minimum version required: 2.14" in module.fail_json.call_args[1]["msg"]
        blade.get_public_keys.assert_not_called()
        blade.post_public_keys.assert_not_called()

    @patch(MODULE + ".PublicKeyPost")
    def test_create_posts_stripped_key(
        self, mock_post, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module(_base_params(public_key="\n" + OPENSSH_KEY + "\n"))
        blade = _blade(_absent())
        _run_main(
            module, blade, mock_ansible_module, mock_get_system, mock_loose_version
        )
        mock_post.assert_called_once_with(public_key=OPENSSH_KEY)
        blade.post_public_keys.assert_called_once_with(
            names=["ca-signer"], public_key=mock_post.return_value
        )
        module.exit_json.assert_called_once()
        result = module.exit_json.call_args[1]
        assert result["changed"] is True
        assert result["public_key"] == {
            "name": "ca-signer",
            "algorithm": "ed25519",
            "key_size": 256,
            "uses": [],
        }

    def test_create_reads_back_when_post_returns_no_items(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module(_base_params(public_key=PEM_KEY))
        blade = _blade(_absent())
        blade.post_public_keys.return_value = _response(items=[])
        blade.get_public_keys.side_effect = [
            _absent(),
            _response(items=[_key(public_key=PEM_KEY)]),
        ]
        _run_main(
            module, blade, mock_ansible_module, mock_get_system, mock_loose_version
        )
        assert blade.get_public_keys.call_count == 2
        assert module.exit_json.call_args[1]["public_key"]["algorithm"] == "ed25519"

    def test_create_check_mode_skips_post(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module(_base_params(public_key=OPENSSH_KEY), check_mode=True)
        blade = _blade(_absent())
        _run_main(
            module, blade, mock_ansible_module, mock_get_system, mock_loose_version
        )
        blade.post_public_keys.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    def test_create_requires_public_key(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module(_base_params(public_key="  "))
        blade = _blade(_absent())
        _run_main(
            module, blade, mock_ansible_module, mock_get_system, mock_loose_version
        )
        blade.post_public_keys.assert_not_called()
        assert "public_key is required" in module.fail_json.call_args[1]["msg"]

    def test_create_fails_on_api_error(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module(_base_params(public_key=OPENSSH_KEY))
        blade = _blade(_absent())
        blade.post_public_keys.return_value = _response(400)
        _run_main(
            module, blade, mock_ansible_module, mock_get_system, mock_loose_version
        )
        module.fail_json.assert_called_once()
        assert (
            "Failed to create public key ca-signer"
            in module.fail_json.call_args[1]["msg"]
        )

    def test_present_existing_same_key_is_idempotent(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        # a different comment on the requested key must not count
        module = _module(_base_params(public_key=OPENSSH_KEY.replace("unit-test", "x")))
        blade = _blade(_response(items=[_key()]))
        blade.get_public_keys_uses.return_value = _response(items=[_use()])
        _run_main(
            module, blade, mock_ansible_module, mock_get_system, mock_loose_version
        )
        blade.post_public_keys.assert_not_called()
        blade.delete_public_keys.assert_not_called()
        result = module.exit_json.call_args[1]
        assert result["changed"] is False
        assert result["public_key"]["uses"] == [
            {"name": "ca-policy", "resource_type": "ssh-certificate-authority-policies"}
        ]

    def test_present_existing_pem_on_array_matches_openssh_request(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        pytest.importorskip("cryptography")
        module = _module(_base_params(public_key=OPENSSH_KEY))
        blade = _blade(_response(items=[_key(public_key=PEM_KEY)]))
        _run_main(
            module, blade, mock_ansible_module, mock_get_system, mock_loose_version
        )
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    def test_present_existing_without_public_key_is_idempotent(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module(_base_params())
        blade = _blade(_response(items=[_key()]))
        _run_main(
            module, blade, mock_ansible_module, mock_get_system, mock_loose_version
        )
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False
        assert module.exit_json.call_args[1]["public_key"]["name"] == "ca-signer"

    def test_present_existing_different_key_fails(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module(_base_params(public_key=OTHER_KEY))
        blade = _blade(_response(items=[_key()]))
        _run_main(
            module, blade, mock_ansible_module, mock_get_system, mock_loose_version
        )
        module.fail_json.assert_called_once()
        assert "cannot be modified" in module.fail_json.call_args[1]["msg"]
        blade.post_public_keys.assert_not_called()
        blade.delete_public_keys.assert_not_called()

    def test_absent_deletes_unused_key(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module(_base_params(state="absent"))
        blade = _blade(_response(items=[_key()]))
        _run_main(
            module, blade, mock_ansible_module, mock_get_system, mock_loose_version
        )
        blade.get_public_keys_uses.assert_called_once_with(names=["ca-signer"])
        blade.delete_public_keys.assert_called_once_with(names=["ca-signer"])
        module.exit_json.assert_called_once_with(changed=True)

    def test_absent_check_mode_skips_delete(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module(_base_params(state="absent"), check_mode=True)
        blade = _blade(_response(items=[_key()]))
        _run_main(
            module, blade, mock_ansible_module, mock_get_system, mock_loose_version
        )
        blade.delete_public_keys.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    def test_absent_refuses_used_key_without_force(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module(_base_params(state="absent"))
        blade = _blade(_response(items=[_key()]))
        blade.get_public_keys_uses.return_value = _response(items=[_use()])
        _run_main(
            module, blade, mock_ansible_module, mock_get_system, mock_loose_version
        )
        blade.delete_public_keys.assert_not_called()
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "ca-policy (ssh-certificate-authority-policies)" in msg
        assert "force: true" in msg

    def test_absent_force_deletes_policies_then_key(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        # the array refuses to delete a key in use, so force deletes the
        # policies that use it first and then the key
        module = _module(_base_params(state="absent", force=True))
        blade = _blade(_response(items=[_key()]))
        blade.get_public_keys_uses.return_value = _response(
            items=[_use(), _use(name="other-policy")]
        )
        _run_main(
            module, blade, mock_ansible_module, mock_get_system, mock_loose_version
        )
        assert blade.delete_ssh_certificate_authority_policies.call_args_list == [
            call(names=["ca-policy"]),
            call(names=["other-policy"]),
        ]
        blade.delete_public_keys.assert_called_once_with(names=["ca-signer"])
        names = [str(c) for c in blade.mock_calls]
        last_policy_delete = max(
            i for i, c in enumerate(names) if "delete_ssh_certificate" in c
        )
        key_delete = names.index("call.delete_public_keys(names=['ca-signer'])")
        assert last_policy_delete < key_delete
        assert module.warn.call_count == 2
        assert "ca-policy" in module.warn.call_args_list[0][0][0]
        module.exit_json.assert_called_once_with(changed=True)

    def test_absent_force_check_mode_deletes_nothing(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module(_base_params(state="absent", force=True), check_mode=True)
        blade = _blade(_response(items=[_key()]))
        blade.get_public_keys_uses.return_value = _response(items=[_use()])
        _run_main(
            module, blade, mock_ansible_module, mock_get_system, mock_loose_version
        )
        blade.delete_ssh_certificate_authority_policies.assert_not_called()
        blade.delete_public_keys.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    def test_absent_force_fails_when_policy_delete_fails(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module(_base_params(state="absent", force=True))
        blade = _blade(_response(items=[_key()]))
        blade.get_public_keys_uses.return_value = _response(items=[_use()])
        blade.delete_ssh_certificate_authority_policies.return_value = _response(
            400, message="Policy has members."
        )
        _run_main(
            module, blade, mock_ansible_module, mock_get_system, mock_loose_version
        )
        blade.delete_public_keys.assert_not_called()
        msg = module.fail_json.call_args[1]["msg"]
        assert "Failed to delete SSH certificate authority policy ca-policy" in msg
        assert "Policy has members." in msg

    def test_absent_force_refuses_a_use_it_cannot_detach(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module(_base_params(state="absent", force=True))
        blade = _blade(_response(items=[_key()]))
        blade.get_public_keys_uses.return_value = _response(
            items=[_use(), _use(name="thing", resource_type="widgets")]
        )
        _run_main(
            module, blade, mock_ansible_module, mock_get_system, mock_loose_version
        )
        blade.delete_ssh_certificate_authority_policies.assert_not_called()
        blade.delete_public_keys.assert_not_called()
        msg = module.fail_json.call_args[1]["msg"]
        assert "thing (widgets)" in msg
        assert "cannot detach" in msg

    def test_absent_other_400_on_read_fails(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        # a bad request is not "absent": state=absent must not report ok
        module = _module(_base_params(state="absent"))
        blade = _blade(_response(400, message="Syntax error in query."))
        _run_main(
            module, blade, mock_ansible_module, mock_get_system, mock_loose_version
        )
        blade.get_public_keys_uses.assert_not_called()
        blade.delete_public_keys.assert_not_called()
        module.exit_json.assert_not_called()
        assert "Syntax error in query." in module.fail_json.call_args[1]["msg"]

    def test_present_other_400_on_read_fails(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        # a bad request is not "absent": state=present must not try to create
        module = _module(_base_params(public_key=OPENSSH_KEY))
        blade = _blade(_response(400, message="Syntax error in query."))
        _run_main(
            module, blade, mock_ansible_module, mock_get_system, mock_loose_version
        )
        blade.post_public_keys.assert_not_called()
        assert "Failed to read public key" in module.fail_json.call_args[1]["msg"]

    def test_absent_missing_key_is_idempotent(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module(_base_params(state="absent"))
        blade = _blade(_absent())
        _run_main(
            module, blade, mock_ansible_module, mock_get_system, mock_loose_version
        )
        blade.get_public_keys_uses.assert_not_called()
        blade.delete_public_keys.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_absent_fails_on_delete_error(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module(_base_params(state="absent"))
        blade = _blade(_response(items=[_key()]))
        blade.delete_public_keys.return_value = _response(400)
        _run_main(
            module, blade, mock_ansible_module, mock_get_system, mock_loose_version
        )
        module.fail_json.assert_called_once()
        assert (
            "Failed to delete public key ca-signer"
            in module.fail_json.call_args[1]["msg"]
        )

    def test_absent_fails_when_uses_cannot_be_read(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module(_base_params(state="absent"))
        blade = _blade(_response(items=[_key()]))
        blade.get_public_keys_uses.return_value = _response(500)
        _run_main(
            module, blade, mock_ansible_module, mock_get_system, mock_loose_version
        )
        blade.delete_public_keys.assert_not_called()
        assert "Failed to read the uses" in module.fail_json.call_args[1]["msg"]

    def test_read_error_fails_before_any_write(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module(_base_params(public_key=OPENSSH_KEY))
        blade = _blade(_response(503))
        _run_main(
            module, blade, mock_ansible_module, mock_get_system, mock_loose_version
        )
        blade.post_public_keys.assert_not_called()
        assert "Failed to read public key" in module.fail_json.call_args[1]["msg"]


NO_NAMES = [
    "ca-signer,ca-signer-2",
    "ca-signer,",
    ",ca-signer",
    "ca-signer*",
    "ca-signer-2*",
    "ca-*",
    "*",
    "",
    "  ",
    "ca-signer\nca-signer-2",
]


@patch(MODULE + ".get_error_message", _error_message)
@patch(MODULE + ".LooseVersion")
@patch(MODULE + ".get_system")
@patch(MODULE + ".AnsibleModule")
@patch(MODULE + ".HAS_PYPURECLIENT", True)
class TestAbsentNamesOneKey:
    """state=absent deletes the key the task names, and no other"""

    def test_module_runs_with_the_name_helpers_of_the_collection(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        real_common = sys.modules["plugins.module_utils.common"]
        for helper in (
            "absent_unless_one_object_name",
            "one_object_name",
            "same_object_name",
        ):
            assert getattr(sys.modules[MODULE], helper) is getattr(real_common, helper)

    @pytest.mark.parametrize("force", [False, True])
    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", NO_NAMES)
    def test_name_of_no_key_ends_the_removal_unchanged(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_loose_version,
        name,
        check_mode,
        force,
    ):
        module = _module(
            _base_params(state="absent", name=name, force=force), check_mode=check_mode
        )
        blade = _array(uses=[_use(), _use(name="policy-2", key="ca-signer-2")])
        _run_main(
            module, blade, mock_ansible_module, mock_get_system, mock_loose_version
        )
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once()
        warning = module.warn.call_args[0][0]
        assert warning.startswith(
            "name {0!r} is not the name of one object: ".format(name)
        )
        assert warning.endswith("Nothing was removed.")
        mock_get_system.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("name", ["ca-signer,ca-signer-2", "ca-*", ""])
    def test_only_a_removing_task_is_settled_by_its_name(
        self, mock_ansible_module, mock_get_system, mock_loose_version, name
    ):
        module = _module(_base_params(name=name), check_mode=True)
        blade = _array()
        _run_main(
            module, blade, mock_ansible_module, mock_get_system, mock_loose_version
        )
        module.warn.assert_not_called()
        mock_get_system.assert_called_once()
        blade.get_public_keys.assert_called_once_with(names=[name])
        blade.delete_public_keys.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["no-such-key", "realm1::ca-signer"])
    def test_missing_key_is_absent_without_a_warning(
        self, mock_ansible_module, mock_get_system, mock_loose_version, name, check_mode
    ):
        module = _module(_base_params(state="absent", name=name), check_mode=check_mode)
        blade = _array()
        _run_main(
            module, blade, mock_ansible_module, mock_get_system, mock_loose_version
        )
        assert blade.mock_calls == [call.get_public_keys(names=[name])]
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", [" ca-signer ", "CA-SIGNER", "Ca-Signer\n"])
    def test_key_is_deleted_under_the_name_the_array_returned(
        self, mock_ansible_module, mock_get_system, mock_loose_version, name, check_mode
    ):
        module = _module(_base_params(state="absent", name=name), check_mode=check_mode)
        blade = _array()
        _run_main(
            module, blade, mock_ansible_module, mock_get_system, mock_loose_version
        )
        expected = [
            call.get_public_keys(names=[name.strip()]),
            call.get_public_keys_uses(names=["ca-signer"]),
        ]
        if not check_mode:
            expected.append(call.delete_public_keys(names=["ca-signer"]))
        assert blade.mock_calls == expected
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_force_deletes_the_policies_of_the_named_key_only(
        self, mock_ansible_module, mock_get_system, mock_loose_version, check_mode
    ):
        """A use that the array reports for a key of another name is left
        alone: its policy is not deleted."""
        module = _module(
            _base_params(state="absent", name="CA-Signer", force=True),
            check_mode=check_mode,
        )
        blade = _blade(_response(items=[_key()]))
        blade.get_public_keys_uses.return_value = _response(
            items=[
                _use(),
                _use(name="policy-2", key="ca-signer-2"),
                _use(name="policy-3", key="CA-SIGNER"),
            ]
        )
        _run_main(
            module, blade, mock_ansible_module, mock_get_system, mock_loose_version
        )
        expected = [
            call.get_public_keys(names=["CA-Signer"]),
            call.get_public_keys_uses(names=["ca-signer"]),
        ]
        if not check_mode:
            expected += [
                call.delete_ssh_certificate_authority_policies(names=["ca-policy"]),
                call.delete_ssh_certificate_authority_policies(names=["policy-3"]),
                call.delete_public_keys(names=["ca-signer"]),
            ]
        assert blade.mock_calls == expected
        module.fail_json.assert_not_called()
        assert module.warn.call_count == (0 if check_mode else 2)
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_use_of_another_key_does_not_count_as_a_use_of_the_named_key(
        self, mock_ansible_module, mock_get_system, mock_loose_version, check_mode
    ):
        module = _module(_base_params(state="absent"), check_mode=check_mode)
        blade = _blade(_response(items=[_key()]))
        blade.get_public_keys_uses.return_value = _response(
            items=[_use(name="policy-2", key="ca-signer-2")]
        )
        _run_main(
            module, blade, mock_ansible_module, mock_get_system, mock_loose_version
        )
        blade.delete_ssh_certificate_authority_policies.assert_not_called()
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_used_key_without_force_is_refused_under_its_stored_name(
        self, mock_ansible_module, mock_get_system, mock_loose_version, check_mode
    ):
        module = _module(
            _base_params(state="absent", name=" CA-SIGNER "), check_mode=check_mode
        )
        blade = _array(uses=[_use()])
        _run_main(
            module, blade, mock_ansible_module, mock_get_system, mock_loose_version
        )
        blade.delete_public_keys.assert_not_called()
        blade.delete_ssh_certificate_authority_policies.assert_not_called()
        module.exit_json.assert_not_called()
        msg = module.fail_json.call_args[1]["msg"]
        assert msg.startswith("Public key ca-signer is used by ca-policy ")

    def test_present_reads_the_uses_under_the_name_of_the_task(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module(_base_params(name="CA-Signer"))
        blade = _array(uses=[_use()])
        _run_main(
            module, blade, mock_ansible_module, mock_get_system, mock_loose_version
        )
        assert blade.mock_calls == [
            call.get_public_keys(names=["CA-Signer"]),
            call.get_public_keys_uses(names=["CA-Signer"]),
        ]
        assert module.exit_json.call_args[1]["public_key"]["uses"] == [
            {"name": "ca-policy", "resource_type": "ssh-certificate-authority-policies"}
        ]


@patch(MODULE + ".get_system")
@patch(MODULE + ".AnsibleModule")
@patch(MODULE + ".HAS_PYPURECLIENT", False)
def test_main_requires_pypureclient(mock_ansible_module, mock_get_system):
    module = _module(_base_params(public_key=OPENSSH_KEY))
    mock_ansible_module.return_value = module
    try:
        main()
    except SystemExit:
        pass
    assert "py-pure-client sdk is required" in module.fail_json.call_args[1]["msg"]
    mock_get_system.assert_not_called()
