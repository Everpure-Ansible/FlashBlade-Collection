# Copyright: (c) 2026, Everpure Ansible Team <pure-ansible-team@everpuredata.com>
# GNU General Public License v3.0+ (see COPYING.GPLv3 or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Unit tests for purefb_dns module."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import importlib
import sys
import fnmatch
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

from plugins.modules.purefb_dns import (
    DOCUMENTATION,
    main,
    _all_https,
    _fail_if_ca_without_https,
    _find_config,
    _https_host,
    _is_https,
    _is_ip_address,
    _realm_of,
    _reference_name,
    _same_name,
    _validate_nameservers,
)
from plugins.module_utils.version import LooseVersion as RealLooseVersion

MODULE = "plugins.modules.purefb_dns"
DOH = "https://192.0.2.53/dns-query"
IP = "192.0.2.53"


@pytest.fixture(autouse=True)
def fleet_message_of_the_collection():
    """Give the module the function that words a context outside the fleet.

    The module imports it from module_utils, which this file replaces with a
    stand-in. The function itself needs no client.
    """
    common = importlib.import_module("plugins.module_utils.common")
    with patch(
        MODULE + ".context_not_in_fleet", common.context_not_in_fleet, create=True
    ):
        yield


def _dedupe(items):
    return list(dict.fromkeys(items))


def _ref(name):
    """Stand-in for pypureclient Reference: a plain dict is easy to assert on."""
    return {"name": name}


def _body(**kwargs):
    """Stand-in for the Dns / DnsPost models: the request body as a dict."""
    return kwargs


def _base_params(**overrides):
    params = {
        "name": "cc46-dns",
        "state": "present",
        "domain": "example.com",
        "source": None,
        "nameservers": None,
        "service": "data",
        "ca_certificate": None,
        "ca_certificate_group": None,
        "context": "",
    }
    params.update(overrides)
    return params


def _module(check_mode=False, **overrides):
    module = Mock()
    module.exit_json = Mock(side_effect=SystemExit)
    module.fail_json = Mock(side_effect=SystemExit)
    module.check_mode = check_mode
    module.params = _base_params(**overrides)
    return module


def _dns(
    name="cc46-dns",
    domain="example.com",
    nameservers=None,
    ca_certificate=None,
    ca_certificate_group=None,
    source=None,
):
    """A DNS configuration as the SDK returns it; absent CA fields raise on getattr."""
    attrs = ["name", "domain", "nameservers", "sources", "services"]
    if ca_certificate:
        attrs.append("ca_certificate")
    if ca_certificate_group:
        attrs.append("ca_certificate_group")
    obj = Mock(spec=attrs)
    obj.name = name
    obj.domain = domain
    obj.nameservers = nameservers or [IP]
    obj.sources = []
    if source:
        reference = Mock(spec=["name"])
        reference.name = source
        obj.sources = [reference]
    obj.services = ["data"]
    if ca_certificate:
        obj.ca_certificate = Mock(spec=["name"])
        obj.ca_certificate.name = ca_certificate
    if ca_certificate_group:
        obj.ca_certificate_group = Mock(spec=["name"])
        obj.ca_certificate_group.name = ca_certificate_group
    return obj


def _response(status_code=200, items=None):
    res = Mock()
    res.status_code = status_code
    res.items = items or []
    res.errors = []
    return res


def _refused(message, status_code=400):
    """An error response as the SDK returns it: errors, and no items at all."""
    res = Mock(spec=["status_code", "errors"])
    res.status_code = status_code
    error = Mock(spec=["message"])
    error.message = message
    res.errors = [error]
    return res


def _error_message(res):
    """Stand-in for get_error_message: the first error of the response."""
    errors = getattr(res, "errors", None)
    return errors[0].message if errors else "boom"


def _blade(configs):
    """Blade whose GET /dns returns the given configurations; writes succeed."""
    blade = Mock()
    blade.get_dns.return_value = _response(items=configs)
    blade.get_certificates.return_value = _response()
    blade.get_certificate_groups.return_value = _response()
    blade.get_network_interfaces.return_value = _response()
    blade.post_dns.return_value = _response()
    blade.patch_dns.return_value = _response()
    blade.delete_dns.return_value = _response()
    return blade


def _run():
    try:
        main()
    except SystemExit:
        pass


def _common(api_version="2.30"):
    """Patches shared by every main() test."""

    def decorator(func):
        for target in (
            patch(MODULE + ".HAS_PYPURECLIENT", True),
            patch(MODULE + ".LooseVersion", RealLooseVersion),
            patch(MODULE + ".get_rest_api_version", Mock(return_value=api_version)),
            patch(MODULE + ".remove_duplicates", _dedupe),
            patch(MODULE + ".get_error_message", _error_message),
            patch(MODULE + ".Reference", _ref),
            patch(MODULE + ".Dns", _body),
            patch(MODULE + ".DnsPost", _body),
        ):
            func = target(func)
        return func

    return decorator


class TestPurefbDnsHelpers:
    """Helper-function unit tests"""

    def test_is_https(self):
        assert _is_https(DOH)
        assert _is_https("HTTPS://192.0.2.53/dns-query")
        assert not _is_https(IP)
        assert not _is_https("http://192.0.2.53/dns-query")

    def test_all_https(self):
        assert _all_https([DOH, "https://192.0.2.54/dns-query"])
        assert not _all_https([DOH, IP])
        assert not _all_https([IP])
        assert not _all_https([])
        assert not _all_https(None)

    def test_https_host(self):
        assert _https_host(DOH) == IP
        assert _https_host("https://192.0.2.53:8443/dns-query") == IP
        assert _https_host("https://192.0.2.53") == IP
        assert _https_host("https://[2001:db8::53]:853/dns-query") == "2001:db8::53"
        assert _https_host("https://dns.example.com/dns-query") == "dns.example.com"

    def test_is_ip_address(self):
        assert _is_ip_address(IP)
        assert _is_ip_address("2001:db8::53")
        assert not _is_ip_address("dns.example.com")
        assert not _is_ip_address("192.0.2")
        assert not _is_ip_address("")

    def test_reference_name(self):
        assert _reference_name(_dns(ca_certificate="cc46-cert"), "ca_certificate") == (
            "cc46-cert"
        )
        assert _reference_name(_dns(), "ca_certificate") is None
        assert _reference_name(_dns(), "ca_certificate_group") is None

    def test_validate_nameservers_accepts_all_ip_and_all_https(self):
        module = _module()
        _validate_nameservers(module, [IP, "192.0.2.54"])
        _validate_nameservers(module, [DOH, "https://[2001:db8::53]/dns-query"])
        module.fail_json.assert_not_called()

    def test_validate_nameservers_rejects_mix(self):
        module = _module()
        try:
            _validate_nameservers(module, [DOH, IP])
        except SystemExit:
            pass
        module.fail_json.assert_called_once()
        assert "not a mix" in module.fail_json.call_args[1]["msg"]

    def test_validate_nameservers_rejects_hostname(self):
        module = _module()
        try:
            _validate_nameservers(module, ["https://dns.example.com/dns-query"])
        except SystemExit:
            pass
        module.fail_json.assert_called_once()
        assert "hostname" in module.fail_json.call_args[1]["msg"]

    def test_fail_if_ca_without_https(self):
        module = _module()
        _fail_if_ca_without_https(module, None, [IP])
        _fail_if_ca_without_https(module, "ca_certificate", [DOH])
        module.fail_json.assert_not_called()
        for nameservers in ([IP], [DOH, IP], [], None):
            try:
                _fail_if_ca_without_https(module, "ca_certificate", nameservers)
            except SystemExit:
                pass
        assert module.fail_json.call_count == 4
        assert "ca_certificate" in module.fail_json.call_args[1]["msg"]


class TestPurefbDnsMain:
    """main() flows on a REST 2.15+ array"""

    @_common()
    @patch(MODULE + ".purefb_argument_spec", Mock(return_value={}))
    @patch(MODULE + ".get_system")
    @patch(MODULE + ".AnsibleModule")
    def test_argument_spec_makes_ca_options_mutually_exclusive(
        self, mock_ansible_module, mock_get_system
    ):
        module = _module(state="absent", name="other")
        mock_ansible_module.return_value = module
        mock_get_system.return_value = _blade([_dns(name="management")])

        _run()

        assert mock_ansible_module.call_args[1]["mutually_exclusive"] == [
            ["ca_certificate", "ca_certificate_group"]
        ]
        spec = mock_ansible_module.call_args[0][0]
        assert spec["ca_certificate"] == {"type": "str"}
        assert spec["ca_certificate_group"] == {"type": "str"}

    # ---------------- create ----------------

    @_common()
    @patch(MODULE + ".get_system")
    @patch(MODULE + ".AnsibleModule")
    def test_create_with_ca_certificate(self, mock_ansible_module, mock_get_system):
        module = _module(nameservers=[DOH], ca_certificate="cc46-cert")
        mock_ansible_module.return_value = module
        blade = _blade([_dns(name="management")])
        mock_get_system.return_value = blade

        _run()

        blade.get_certificates.assert_called_once_with(names=["cc46-cert"])
        blade.post_dns.assert_called_once()
        assert blade.post_dns.call_args[1]["names"] == ["cc46-dns"]
        assert blade.post_dns.call_args[1]["dns"] == {
            "services": ["data"],
            "domain": "example.com",
            "nameservers": [DOH],
            "ca_certificate": {"name": "cc46-cert"},
        }
        assert module.exit_json.call_args[1]["changed"] is True

    @_common()
    @patch(MODULE + ".get_system")
    @patch(MODULE + ".AnsibleModule")
    def test_create_with_ca_certificate_group(
        self, mock_ansible_module, mock_get_system
    ):
        module = _module(nameservers=[DOH], ca_certificate_group="cc46-grp")
        mock_ansible_module.return_value = module
        blade = _blade([_dns(name="management")])
        mock_get_system.return_value = blade

        _run()

        blade.get_certificate_groups.assert_called_once_with(names=["cc46-grp"])
        blade.get_certificates.assert_not_called()
        body = blade.post_dns.call_args[1]["dns"]
        assert body["ca_certificate_group"] == {"name": "cc46-grp"}
        assert "ca_certificate" not in body
        assert module.exit_json.call_args[1]["changed"] is True

    @_common()
    @patch(MODULE + ".get_system")
    @patch(MODULE + ".AnsibleModule")
    def test_create_plain_ip_sends_no_ca_fields(
        self, mock_ansible_module, mock_get_system
    ):
        module = _module(nameservers=[IP, IP, "192.0.2.54"], source="vip1")
        mock_ansible_module.return_value = module
        blade = _blade([_dns(name="management")])
        mock_get_system.return_value = blade

        _run()

        blade.get_certificates.assert_not_called()
        blade.get_certificate_groups.assert_not_called()
        assert blade.post_dns.call_args[1]["dns"] == {
            "services": ["data"],
            "domain": "example.com",
            "nameservers": [IP, "192.0.2.54"],
            "sources": [{"name": "vip1"}],
        }

    @_common()
    @patch(MODULE + ".get_system")
    @patch(MODULE + ".AnsibleModule")
    def test_create_management_service_ignores_source(
        self, mock_ansible_module, mock_get_system
    ):
        module = _module(
            name="mgmt2", nameservers=[IP], service="management", source="vip1"
        )
        mock_ansible_module.return_value = module
        blade = _blade([_dns(name="management")])
        mock_get_system.return_value = blade

        _run()

        assert blade.post_dns.call_args[1]["dns"] == {
            "services": ["management"],
            "domain": "example.com",
            "nameservers": [IP],
        }

    @_common()
    @patch(MODULE + ".get_system")
    @patch(MODULE + ".AnsibleModule")
    def test_create_check_mode_skips_post(self, mock_ansible_module, mock_get_system):
        module = _module(check_mode=True, nameservers=[DOH], ca_certificate="cc46-cert")
        mock_ansible_module.return_value = module
        blade = _blade([_dns(name="management")])
        mock_get_system.return_value = blade

        _run()

        blade.post_dns.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    @_common()
    @patch(MODULE + ".get_system")
    @patch(MODULE + ".AnsibleModule")
    def test_create_ca_without_nameservers_fails(
        self, mock_ansible_module, mock_get_system
    ):
        module = _module(ca_certificate="cc46-cert")
        mock_ansible_module.return_value = module
        blade = _blade([_dns(name="management")])
        mock_get_system.return_value = blade

        _run()

        blade.post_dns.assert_not_called()
        module.fail_json.assert_called_once()
        assert "https://" in module.fail_json.call_args[1]["msg"]

    @_common()
    @patch(MODULE + ".get_system")
    @patch(MODULE + ".AnsibleModule")
    def test_create_api_error_is_reported(self, mock_ansible_module, mock_get_system):
        module = _module(nameservers=[DOH], ca_certificate="cc46-cert")
        mock_ansible_module.return_value = module
        blade = _blade([_dns(name="management")])
        blade.post_dns.return_value = _response(status_code=400)
        mock_get_system.return_value = blade

        _run()

        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "cc46-dns" in msg
        assert "boom" in msg

    # ---------------- validation before any write ----------------

    @_common()
    @patch(MODULE + ".get_system")
    @patch(MODULE + ".AnsibleModule")
    def test_ca_with_ip_nameservers_fails_before_write(
        self, mock_ansible_module, mock_get_system
    ):
        module = _module(nameservers=[IP], ca_certificate="cc46-cert")
        mock_ansible_module.return_value = module
        blade = _blade([_dns()])
        mock_get_system.return_value = blade

        _run()

        blade.get_dns.assert_not_called()
        blade.post_dns.assert_not_called()
        blade.patch_dns.assert_not_called()
        module.fail_json.assert_called_once()
        assert "ca_certificate" in module.fail_json.call_args[1]["msg"]

    @_common()
    @patch(MODULE + ".get_system")
    @patch(MODULE + ".AnsibleModule")
    def test_mixed_nameservers_fail_before_write(
        self, mock_ansible_module, mock_get_system
    ):
        module = _module(nameservers=[DOH, IP], ca_certificate="cc46-cert")
        mock_ansible_module.return_value = module
        blade = _blade([_dns()])
        mock_get_system.return_value = blade

        _run()

        blade.patch_dns.assert_not_called()
        blade.post_dns.assert_not_called()
        assert "not a mix" in module.fail_json.call_args[1]["msg"]

    @_common()
    @patch(MODULE + ".get_system")
    @patch(MODULE + ".AnsibleModule")
    def test_https_hostname_fails_before_write(
        self, mock_ansible_module, mock_get_system
    ):
        module = _module(
            nameservers=["https://dns.example.com/dns-query"],
            ca_certificate="cc46-cert",
        )
        mock_ansible_module.return_value = module
        blade = _blade([_dns()])
        mock_get_system.return_value = blade

        _run()

        blade.patch_dns.assert_not_called()
        assert "hostname" in module.fail_json.call_args[1]["msg"]

    @_common(api_version="2.24")
    @patch(MODULE + ".get_system")
    @patch(MODULE + ".AnsibleModule")
    def test_version_gate_https_nameservers(self, mock_ansible_module, mock_get_system):
        module = _module(nameservers=[DOH])
        mock_ansible_module.return_value = module
        blade = _blade([_dns()])
        mock_get_system.return_value = blade

        _run()

        blade.get_dns.assert_not_called()
        blade.patch_dns.assert_not_called()
        module.fail_json.assert_called_once()
        assert "2.25" in module.fail_json.call_args[1]["msg"]

    @_common(api_version="2.24")
    @patch(MODULE + ".get_system")
    @patch(MODULE + ".AnsibleModule")
    def test_version_gate_ca_option(self, mock_ansible_module, mock_get_system):
        module = _module(ca_certificate_group="cc46-grp")
        mock_ansible_module.return_value = module
        blade = _blade([_dns()])
        mock_get_system.return_value = blade

        _run()

        blade.get_certificate_groups.assert_not_called()
        blade.patch_dns.assert_not_called()
        assert "2.25" in module.fail_json.call_args[1]["msg"]

    @_common(api_version="2.24")
    @patch(MODULE + ".get_system")
    @patch(MODULE + ".AnsibleModule")
    def test_plain_ip_update_still_works_below_doh_version(
        self, mock_ansible_module, mock_get_system
    ):
        module = _module(nameservers=["192.0.2.54"])
        mock_ansible_module.return_value = module
        blade = _blade([_dns()])
        mock_get_system.return_value = blade

        _run()

        module.fail_json.assert_not_called()
        assert blade.patch_dns.call_args[1]["dns"] == {
            "domain": "example.com",
            "nameservers": ["192.0.2.54"],
        }

    @_common()
    @patch(MODULE + ".get_system")
    @patch(MODULE + ".AnsibleModule")
    def test_missing_certificate_fails_before_write(
        self, mock_ansible_module, mock_get_system
    ):
        module = _module(nameservers=[DOH], ca_certificate="cc46-missing")
        mock_ansible_module.return_value = module
        blade = _blade([_dns(name="management")])
        blade.get_certificates.return_value = _refused("Certificate does not exist.")
        mock_get_system.return_value = blade

        _run()

        blade.post_dns.assert_not_called()
        msg = module.fail_json.call_args[1]["msg"]
        assert "Certificate cc46-missing does not exist" in msg

    @_common()
    @patch(MODULE + ".get_system")
    @patch(MODULE + ".AnsibleModule")
    def test_missing_certificate_group_fails_before_write(
        self, mock_ansible_module, mock_get_system
    ):
        module = _module(nameservers=[DOH], ca_certificate_group="cc46-missing")
        mock_ansible_module.return_value = module
        blade = _blade([_dns()])
        blade.get_certificate_groups.return_value = _refused(
            "Certificate group does not exist."
        )
        mock_get_system.return_value = blade

        _run()

        blade.patch_dns.assert_not_called()
        msg = module.fail_json.call_args[1]["msg"]
        assert "Certificate group cc46-missing does not exist" in msg

    # ---------------- update ----------------

    @_common()
    @patch(MODULE + ".get_system")
    @patch(MODULE + ".AnsibleModule")
    def test_update_moves_to_https_with_ca_in_one_patch(
        self, mock_ansible_module, mock_get_system
    ):
        module = _module(nameservers=[DOH], ca_certificate="cc46-cert")
        mock_ansible_module.return_value = module
        blade = _blade([_dns()])
        mock_get_system.return_value = blade

        _run()

        blade.patch_dns.assert_called_once()
        assert blade.patch_dns.call_args[1]["names"] == ["cc46-dns"]
        assert blade.patch_dns.call_args[1]["dns"] == {
            "domain": "example.com",
            "nameservers": [DOH],
            "ca_certificate": {"name": "cc46-cert"},
        }
        assert module.exit_json.call_args[1]["changed"] is True

    @_common()
    @patch(MODULE + ".get_system")
    @patch(MODULE + ".AnsibleModule")
    def test_update_idempotent_when_ca_matches(
        self, mock_ansible_module, mock_get_system
    ):
        module = _module(nameservers=[DOH], ca_certificate="cc46-cert")
        mock_ansible_module.return_value = module
        blade = _blade([_dns(nameservers=[DOH], ca_certificate="cc46-cert")])
        mock_get_system.return_value = blade

        _run()

        blade.patch_dns.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    @_common()
    @patch(MODULE + ".get_system")
    @patch(MODULE + ".AnsibleModule")
    def test_update_changes_ca_on_existing_https_config(
        self, mock_ansible_module, mock_get_system
    ):
        module = _module(ca_certificate="cc46-other")
        mock_ansible_module.return_value = module
        blade = _blade([_dns(nameservers=[DOH], ca_certificate="cc46-cert")])
        mock_get_system.return_value = blade

        _run()

        # nameservers always travel with a CA change: the array rejects a
        # certificate change without them
        assert blade.patch_dns.call_args[1]["dns"] == {
            "domain": "example.com",
            "nameservers": [DOH],
            "ca_certificate": {"name": "cc46-other"},
        }
        assert module.exit_json.call_args[1]["changed"] is True

    @_common()
    @patch(MODULE + ".get_system")
    @patch(MODULE + ".AnsibleModule")
    def test_update_swaps_certificate_for_group(
        self, mock_ansible_module, mock_get_system
    ):
        module = _module(ca_certificate_group="cc46-grp")
        mock_ansible_module.return_value = module
        blade = _blade([_dns(nameservers=[DOH], ca_certificate="cc46-cert")])
        mock_get_system.return_value = blade

        _run()

        body = blade.patch_dns.call_args[1]["dns"]
        assert body["ca_certificate_group"] == {"name": "cc46-grp"}
        assert "ca_certificate" not in body
        assert module.exit_json.call_args[1]["changed"] is True

    @_common()
    @patch(MODULE + ".get_system")
    @patch(MODULE + ".AnsibleModule")
    def test_update_swaps_group_for_certificate(
        self, mock_ansible_module, mock_get_system
    ):
        module = _module(ca_certificate="cc46-cert")
        mock_ansible_module.return_value = module
        blade = _blade([_dns(nameservers=[DOH], ca_certificate_group="cc46-grp")])
        mock_get_system.return_value = blade

        _run()

        blade.get_certificates.assert_called_once_with(names=["cc46-cert"])
        assert blade.patch_dns.call_args[1]["dns"] == {
            "domain": "example.com",
            "nameservers": [DOH],
            "ca_certificate": {"name": "cc46-cert"},
        }
        assert module.exit_json.call_args[1]["changed"] is True

    @_common()
    @patch(MODULE + ".get_system")
    @patch(MODULE + ".AnsibleModule")
    def test_update_new_https_nameservers_carry_current_ca(
        self, mock_ansible_module, mock_get_system
    ):
        """New https:// nameservers without a CA option keep the current CA."""
        new_doh = "https://192.0.2.54/dns-query"
        module = _module(nameservers=[new_doh])
        mock_ansible_module.return_value = module
        blade = _blade([_dns(nameservers=[DOH], ca_certificate="cc46-cert")])
        mock_get_system.return_value = blade

        _run()

        blade.get_certificates.assert_not_called()
        assert blade.patch_dns.call_args[1]["dns"] == {
            "domain": "example.com",
            "nameservers": [new_doh],
            "ca_certificate": {"name": "cc46-cert"},
        }
        assert module.exit_json.call_args[1]["changed"] is True

    @_common()
    @patch(MODULE + ".get_system")
    @patch(MODULE + ".AnsibleModule")
    def test_update_revert_to_ip_sends_no_ca(
        self, mock_ansible_module, mock_get_system
    ):
        module = _module(nameservers=[IP])
        mock_ansible_module.return_value = module
        blade = _blade([_dns(nameservers=[DOH], ca_certificate="cc46-cert")])
        mock_get_system.return_value = blade

        _run()

        assert blade.patch_dns.call_args[1]["dns"] == {
            "domain": "example.com",
            "nameservers": [IP],
        }
        assert module.exit_json.call_args[1]["changed"] is True

    @_common()
    @patch(MODULE + ".get_system")
    @patch(MODULE + ".AnsibleModule")
    def test_update_domain_only_carries_current_ca(
        self, mock_ansible_module, mock_get_system
    ):
        module = _module(domain="example.net")
        mock_ansible_module.return_value = module
        blade = _blade([_dns(nameservers=[DOH], ca_certificate_group="cc46-grp")])
        mock_get_system.return_value = blade

        _run()

        blade.get_certificate_groups.assert_not_called()
        assert blade.patch_dns.call_args[1]["dns"] == {
            "domain": "example.net",
            "nameservers": [DOH],
            "ca_certificate_group": {"name": "cc46-grp"},
        }
        assert module.exit_json.call_args[1]["changed"] is True

    @_common()
    @patch(MODULE + ".get_system")
    @patch(MODULE + ".AnsibleModule")
    def test_update_ca_on_ip_config_without_nameservers_fails(
        self, mock_ansible_module, mock_get_system
    ):
        module = _module(ca_certificate="cc46-cert")
        mock_ansible_module.return_value = module
        blade = _blade([_dns()])
        mock_get_system.return_value = blade

        _run()

        blade.patch_dns.assert_not_called()
        module.fail_json.assert_called_once()
        assert "https://" in module.fail_json.call_args[1]["msg"]

    @_common()
    @patch(MODULE + ".get_system")
    @patch(MODULE + ".AnsibleModule")
    def test_update_check_mode_skips_patch(self, mock_ansible_module, mock_get_system):
        module = _module(check_mode=True, nameservers=[DOH], ca_certificate="cc46-cert")
        mock_ansible_module.return_value = module
        blade = _blade([_dns()])
        mock_get_system.return_value = blade

        _run()

        blade.patch_dns.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    @_common()
    @patch(MODULE + ".get_system")
    @patch(MODULE + ".AnsibleModule")
    def test_update_keeps_source_fix(self, mock_ansible_module, mock_get_system):
        """A source given by the caller is sent as a reference; none otherwise."""
        module = _module(nameservers=[DOH], ca_certificate="cc46-cert", source="vip1")
        mock_ansible_module.return_value = module
        blade = _blade([_dns()])
        mock_get_system.return_value = blade

        _run()

        assert blade.patch_dns.call_args[1]["dns"]["sources"] == [{"name": "vip1"}]

    @_common()
    @patch(MODULE + ".get_system")
    @patch(MODULE + ".AnsibleModule")
    def test_update_api_error_is_reported(self, mock_ansible_module, mock_get_system):
        module = _module(nameservers=[DOH])
        mock_ansible_module.return_value = module
        blade = _blade([_dns()])
        blade.patch_dns.return_value = _response(status_code=400)
        mock_get_system.return_value = blade

        _run()

        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "cc46-dns" in msg
        assert "boom" in msg

    # ---------------- delete ----------------

    @_common()
    @patch(MODULE + ".get_system")
    @patch(MODULE + ".AnsibleModule")
    def test_delete_existing(self, mock_ansible_module, mock_get_system):
        module = _module(state="absent")
        mock_ansible_module.return_value = module
        blade = _blade([_dns()])
        mock_get_system.return_value = blade

        _run()

        blade.delete_dns.assert_called_once_with(names=["cc46-dns"])
        assert module.exit_json.call_args[1]["changed"] is True

    @_common()
    @patch(MODULE + ".get_system")
    @patch(MODULE + ".AnsibleModule")
    def test_delete_missing_is_noop(self, mock_ansible_module, mock_get_system):
        module = _module(state="absent")
        mock_ansible_module.return_value = module
        blade = _blade([_dns(name="management")])
        mock_get_system.return_value = blade

        _run()

        blade.delete_dns.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    @_common()
    @patch(MODULE + ".get_system")
    @patch(MODULE + ".AnsibleModule")
    def test_delete_management_refused(self, mock_ansible_module, mock_get_system):
        module = _module(state="absent", name="management")
        mock_ansible_module.return_value = module
        blade = _blade([_dns(name="management")])
        mock_get_system.return_value = blade

        _run()

        blade.delete_dns.assert_not_called()
        assert "cannot be deleted" in module.fail_json.call_args[1]["msg"]


# ---------------- names without regard to case, realms, refused reads ----------------

RDNS = "realm-1::cc46-dns"
RVIP = "realm-1::cc46-vip"
RCERT = "realm-1::cc46-cert"


def _named(name):
    obj = Mock(spec=["name"])
    obj.name = name
    return obj


def _by_name(objects, kind):
    """A GET that answers as the array does.

    Names match without regard to case, the stored spelling comes back, and
    a name the array does not hold is a 400 "<kind> does not exist.".
    """

    def get(names=None, **_kwargs):
        if names is None:
            return _response(items=list(objects))
        wanted = [name.lower() for name in names]
        found = [obj for obj in objects if obj.name.lower() in wanted]
        if len(found) != len(wanted):
            return _refused("{0} does not exist.".format(kind))
        return _response(items=found)

    return Mock(side_effect=get)


def _array(configs, interfaces=(), certificates=(), groups=()):
    """Blade holding the given objects; writes succeed."""
    blade = Mock()
    blade.get_dns = _by_name(configs, "DNS")
    blade.get_network_interfaces = _by_name(
        [_named(name) for name in interfaces], "Network"
    )
    blade.get_certificates = _by_name(
        [_named(name) for name in certificates], "Certificate"
    )
    blade.get_certificate_groups = _by_name(
        [_named(name) for name in groups], "Certificate group"
    )
    blade.post_dns.return_value = _response()
    blade.patch_dns.return_value = _response()
    blade.delete_dns.return_value = _response()
    return blade


def _main(module, blade, api_version="2.30"):
    """Run main() for one task against one array."""
    with patch(MODULE + ".AnsibleModule", return_value=module), patch(
        MODULE + ".get_system", return_value=blade
    ), patch(MODULE + ".HAS_PYPURECLIENT", True), patch(
        MODULE + ".LooseVersion", RealLooseVersion
    ), patch(
        MODULE + ".get_rest_api_version", Mock(return_value=api_version)
    ), patch(
        MODULE + ".remove_duplicates", _dedupe
    ), patch(
        MODULE + ".get_error_message", _error_message
    ), patch(
        MODULE + ".Reference", _ref
    ), patch(
        MODULE + ".Dns", _body
    ), patch(
        MODULE + ".DnsPost", _body
    ):
        _run()


def _no_write(blade):
    blade.post_dns.assert_not_called()
    blade.patch_dns.assert_not_called()
    blade.delete_dns.assert_not_called()


class TestPurefbDnsRealmHelpers:
    """Name helpers"""

    def test_realm_of(self):
        assert _realm_of(RDNS) == "realm-1"
        assert _realm_of("cc46-dns") == ""
        assert _realm_of("") == ""
        assert _realm_of(None) == ""

    def test_same_name_ignores_case(self):
        assert _same_name("REALM-1::cc46-dns", "realm-1::CC46-DNS")
        assert _same_name(None, "")
        assert not _same_name(RDNS, "cc46-dns")

    def test_find_config_returns_the_stored_object(self):
        configs = [_dns(name="management"), _dns(name=RDNS)]
        assert _find_config(configs, "REALM-1::CC46-dns") is configs[1]
        assert _find_config(configs, "cc46-dns") is None
        assert _find_config([], "cc46-dns") is None


class TestPurefbDnsLetterCase:
    """The array matches names without regard to case; so does the module"""

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_name_in_another_case_is_the_same_configuration(self, check_mode):
        module = _module(
            check_mode=check_mode,
            name="REALM-1::CC46-DNS",
            nameservers=[IP],
            source=RVIP,
        )
        blade = _array(
            [_dns(name="management"), _dns(name=RDNS, source=RVIP)],
            interfaces=[RVIP],
        )

        _main(module, blade)

        _no_write(blade)
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    def test_name_in_another_case_changes_the_stored_configuration(self):
        module = _module(name="REALM-1::CC46-DNS", domain="example.net")
        blade = _array([_dns(name="management"), _dns(name=RDNS, source=RVIP)])

        _main(module, blade)

        blade.post_dns.assert_not_called()
        assert blade.get_dns.call_args_list[-1] == call(names=[RDNS])
        assert blade.patch_dns.call_args[1]["names"] == [RDNS]
        assert blade.patch_dns.call_args[1]["dns"] == {
            "domain": "example.net",
            "nameservers": [IP],
        }
        assert module.exit_json.call_args[1]["changed"] is True

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_delete_by_a_name_in_another_case(self, check_mode):
        module = _module(check_mode=check_mode, state="absent", name="CC46-DNS")
        blade = _array([_dns(name="management"), _dns()])

        _main(module, blade)

        if check_mode:
            blade.delete_dns.assert_not_called()
        else:
            blade.delete_dns.assert_called_once_with(names=["cc46-dns"])
        assert module.exit_json.call_args[1]["changed"] is True

    def test_management_in_another_case_is_not_deleted(self):
        module = _module(state="absent", name="MANAGEMENT")
        blade = _array([_dns(name="management")])

        _main(module, blade)

        _no_write(blade)
        assert "cannot be deleted" in module.fail_json.call_args[1]["msg"]

    def test_source_in_another_case_is_not_a_change(self):
        module = _module(name=RDNS, source="REALM-1::CC46-VIP")
        blade = _array([_dns(name=RDNS, source=RVIP)], interfaces=[RVIP])

        _main(module, blade)

        _no_write(blade)
        assert module.exit_json.call_args[1]["changed"] is False

    def test_another_source_is_a_change(self):
        new_source = "realm-1::cc46-vip2"
        module = _module(name=RDNS, source=new_source)
        blade = _array([_dns(name=RDNS, source=RVIP)], interfaces=[RVIP, new_source])

        _main(module, blade)

        assert blade.patch_dns.call_args[1]["dns"]["sources"] == [{"name": new_source}]
        assert module.exit_json.call_args[1]["changed"] is True

    @pytest.mark.parametrize(
        "param, stored, wanted",
        [
            ("ca_certificate", RCERT, "REALM-1::CC46-CERT"),
            ("ca_certificate_group", "realm-1::cc46-grp", "Realm-1::CC46-Grp"),
        ],
    )
    def test_ca_reference_in_another_case_is_not_a_change(self, param, stored, wanted):
        module = _module(name=RDNS, nameservers=[DOH], **{param: wanted})
        blade = _array(
            [_dns(name=RDNS, nameservers=[DOH], source=RVIP, **{param: stored})],
            certificates=[stored],
            groups=[stored],
        )

        _main(module, blade)

        _no_write(blade)
        assert module.exit_json.call_args[1]["changed"] is False

    @pytest.mark.parametrize(
        "param, stored, wanted",
        [
            ("ca_certificate", "cc46-cert", "CC46-CERT"),
            ("ca_certificate_group", "cc46-grp", "Cc46-Grp"),
            ("ca_certificate", RCERT, "REALM-1::CC46-CERT"),
        ],
    )
    def test_ca_reference_is_sent_in_the_stored_spelling(self, param, stored, wanted):
        """The array refuses the reference in another case: "... does not exist."."""
        name = RDNS if "::" in stored else "cc46-dns"
        source = RVIP if "::" in stored else None
        module = _module(
            name=name, domain="example.net", nameservers=[DOH], **{param: wanted}
        )
        blade = _array(
            [_dns(name=name, nameservers=[DOH], source=source, **{param: stored})],
            certificates=[stored],
            groups=[stored],
        )

        _main(module, blade)

        module.fail_json.assert_not_called()
        body = blade.patch_dns.call_args[1]["dns"]
        assert body["domain"] == "example.net"
        assert body[param] == {"name": stored}
        assert module.exit_json.call_args[1]["changed"] is True

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_switch_to_a_group_named_in_another_case(self, check_mode):
        module = _module(
            check_mode=check_mode, nameservers=[DOH], ca_certificate_group="CC46-GRP"
        )
        blade = _array(
            [_dns(nameservers=[DOH], ca_certificate="cc46-cert")],
            certificates=["cc46-cert"],
            groups=["cc46-grp"],
        )

        _main(module, blade)

        blade.get_certificate_groups.assert_called_once_with(names=["CC46-GRP"])
        if check_mode:
            _no_write(blade)
        else:
            body = blade.patch_dns.call_args[1]["dns"]
            assert body["ca_certificate_group"] == {"name": "cc46-grp"}
            assert "ca_certificate" not in body
        assert module.exit_json.call_args[1]["changed"] is True

    def test_create_sends_the_ca_reference_in_the_stored_spelling(self):
        module = _module(nameservers=[DOH], ca_certificate="CC46-Cert")
        blade = _array([_dns(name="management")], certificates=["cc46-cert"])

        _main(module, blade)

        module.fail_json.assert_not_called()
        assert blade.post_dns.call_args[1]["dns"]["ca_certificate"] == {
            "name": "cc46-cert"
        }

    def test_ca_reference_is_sent_as_given_with_a_context(self):
        """The certificate is read locally; its name belongs to the fleet member."""
        module = _module(
            nameservers=[DOH], ca_certificate="CC46-Cert", context="member-2"
        )
        blade = _array([_dns(name="management")], certificates=["cc46-cert"])

        _main(module, blade)

        module.fail_json.assert_not_called()
        assert blade.post_dns.call_args[1]["context_names"] == ["member-2"]
        assert blade.post_dns.call_args[1]["dns"]["ca_certificate"] == {
            "name": "CC46-Cert"
        }

    def test_unchanged_ca_reference_with_a_context_keeps_the_stored_spelling(self):
        """The current reference comes from the fleet member that holds it."""
        module = _module(
            domain="example.net",
            nameservers=[DOH],
            ca_certificate="CC46-CERT",
            context="member-2",
        )
        blade = _array(
            [_dns(nameservers=[DOH], ca_certificate="cc46-cert")],
            certificates=["CC46-Cert"],
        )

        _main(module, blade)

        module.fail_json.assert_not_called()
        assert blade.patch_dns.call_args[1]["context_names"] == ["member-2"]
        assert blade.patch_dns.call_args[1]["dns"]["ca_certificate"] == {
            "name": "cc46-cert"
        }

    def test_ca_reference_is_kept_when_the_read_returns_no_item(self):
        module = _module(nameservers=[DOH], ca_certificate="cc46-cert")
        blade = _array([_dns(name="management")])
        blade.get_certificates = Mock(return_value=_response())

        _main(module, blade)

        assert blade.post_dns.call_args[1]["dns"]["ca_certificate"] == {
            "name": "cc46-cert"
        }


class TestPurefbDnsRealm:
    """A configuration named realm::name, and its references"""

    def test_create_in_a_realm(self):
        module = _module(
            name=RDNS,
            nameservers=[DOH],
            source="REALM-1::cc46-vip",
            ca_certificate="Realm-1::cc46-cert",
        )
        blade = _array(
            [_dns(name="management"), _dns()],
            interfaces=[RVIP],
            certificates=[RCERT],
        )

        _main(module, blade)

        module.fail_json.assert_not_called()
        assert blade.post_dns.call_args[1]["names"] == [RDNS]
        assert blade.post_dns.call_args[1]["dns"] == {
            "services": ["data"],
            "domain": "example.com",
            "nameservers": [DOH],
            "sources": [{"name": RVIP}],
            "ca_certificate": {"name": RCERT},
        }
        assert module.exit_json.call_args[1]["changed"] is True

    def test_namesakes_in_other_scopes_are_left_alone(self):
        """The array-level namesake is neither read by name nor written."""
        module = _module(name=RDNS, domain="example.net")
        blade = _array(
            [
                _dns(name="cc46-dns"),
                _dns(name="realm-2::cc46-dns", source="realm-2::cc46-vip"),
                _dns(name=RDNS, source=RVIP),
            ]
        )

        _main(module, blade)

        assert blade.get_dns.call_args_list == [call(), call(names=[RDNS])]
        blade.patch_dns.assert_called_once()
        assert blade.patch_dns.call_args[1]["names"] == [RDNS]

    def test_update_without_source_option_sends_no_source(self):
        module = _module(name=RDNS, domain="example.net")
        blade = _array([_dns(name=RDNS, source=RVIP)])

        _main(module, blade)

        assert "sources" not in blade.patch_dns.call_args[1]["dns"]
        assert module.exit_json.call_args[1]["changed"] is True

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_realm_configuration_cannot_give_up_its_source(self, check_mode):
        module = _module(check_mode=check_mode, name=RDNS, source="")
        blade = _array([_dns(name=RDNS, source=RVIP)], interfaces=[RVIP])

        _main(module, blade)

        _no_write(blade)
        module.exit_json.assert_not_called()
        msg = module.fail_json.call_args[1]["msg"]
        assert RDNS in msg
        assert "cannot be left without a source" in msg

    def test_array_level_configuration_can_still_clear_its_source(self):
        module = _module(source="")
        blade = _array([_dns(source="cc46-vip")], interfaces=["cc46-vip"])

        _main(module, blade)

        module.fail_json.assert_not_called()
        assert blade.patch_dns.call_args[1]["dns"]["sources"] == [{"name": ""}]
        assert module.exit_json.call_args[1]["changed"] is True

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("source", [None, ""])
    def test_create_in_a_realm_needs_a_source(self, source, check_mode):
        module = _module(
            check_mode=check_mode, name=RDNS, nameservers=[IP], source=source
        )
        blade = _array([_dns(name="management"), _dns()])

        _main(module, blade)

        _no_write(blade)
        module.exit_json.assert_not_called()
        msg = module.fail_json.call_args[1]["msg"]
        assert "needs a source" in msg
        assert "realm-1::<interface>" in msg

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_create_in_a_realm_refuses_the_management_service(self, check_mode):
        module = _module(
            check_mode=check_mode,
            name=RDNS,
            nameservers=[IP],
            source=RVIP,
            service="management",
        )
        blade = _array([_dns(name="management")], interfaces=[RVIP])

        _main(module, blade)

        _no_write(blade)
        module.exit_json.assert_not_called()
        assert "only the data service" in module.fail_json.call_args[1]["msg"]

    def test_array_level_create_needs_no_source(self):
        module = _module(nameservers=[IP])
        blade = _array([_dns(name="management")])

        _main(module, blade)

        module.fail_json.assert_not_called()
        assert "sources" not in blade.post_dns.call_args[1]["dns"]

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("exists", [False, True])
    @pytest.mark.parametrize("source", ["cc46-vip", "realm-2::cc46-vip"])
    def test_realm_configuration_refuses_a_source_outside_its_realm(
        self, source, exists, check_mode
    ):
        module = _module(
            check_mode=check_mode, name=RDNS, nameservers=[IP], source=source
        )
        configs = [_dns(name="management")]
        if exists:
            configs.append(_dns(name=RDNS, source=RVIP))
        blade = _array(configs, interfaces=["cc46-vip", "realm-2::cc46-vip", RVIP])

        _main(module, blade)

        blade.get_dns.assert_not_called()
        blade.get_network_interfaces.assert_not_called()
        _no_write(blade)
        module.exit_json.assert_not_called()
        msg = module.fail_json.call_args[1]["msg"]
        assert "Source {0} is not in realm realm-1".format(source) in msg
        assert "realm-1::<interface>" in msg

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_array_level_configuration_refuses_a_source_in_a_realm(self, check_mode):
        module = _module(check_mode=check_mode, source=RVIP)
        blade = _array([_dns()], interfaces=[RVIP])

        _main(module, blade)

        blade.get_network_interfaces.assert_not_called()
        _no_write(blade)
        module.exit_json.assert_not_called()
        msg = module.fail_json.call_args[1]["msg"]
        assert "Source {0} is in a realm".format(RVIP) in msg
        assert "cc46-dns is not in a realm" in msg

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "param, value",
        [
            ("ca_certificate", "global"),
            ("ca_certificate", "realm-2::cc46-cert"),
            ("ca_certificate_group", "cc46-grp"),
        ],
    )
    def test_realm_configuration_refuses_a_certificate_outside_its_realm(
        self, param, value, check_mode
    ):
        module = _module(
            check_mode=check_mode,
            name=RDNS,
            nameservers=[DOH],
            source=RVIP,
            **{param: value}
        )
        blade = _array(
            [_dns(name="management")],
            interfaces=[RVIP],
            certificates=["global", "realm-2::cc46-cert"],
            groups=["cc46-grp"],
        )

        _main(module, blade)

        blade.get_certificates.assert_not_called()
        blade.get_certificate_groups.assert_not_called()
        _no_write(blade)
        module.exit_json.assert_not_called()
        msg = module.fail_json.call_args[1]["msg"]
        assert "{0} {1} is not in realm realm-1".format(param, value) in msg
        assert "realm-1::<name>" in msg

    def test_array_level_configuration_with_a_realm_certificate_is_left_to_the_array(
        self,
    ):
        module = _module(nameservers=[DOH], ca_certificate=RCERT)
        blade = _array([_dns(name="management")], certificates=[RCERT])

        _main(module, blade)

        module.fail_json.assert_not_called()
        blade.get_certificates.assert_called_once_with(names=[RCERT])
        assert blade.post_dns.call_args[1]["dns"]["ca_certificate"] == {"name": RCERT}

    def test_absent_is_not_held_to_the_realm_rules(self):
        module = _module(state="absent", name=RDNS, source="cc46-vip")
        blade = _array([_dns(name=RDNS, source=RVIP)], interfaces=["cc46-vip"])

        _main(module, blade)

        module.fail_json.assert_not_called()
        blade.delete_dns.assert_called_once_with(names=[RDNS])

    def test_realm_rules_are_not_applied_below_the_multiple_dns_version(self):
        """REST below 2.15 has one configuration and ignores name and source."""
        module = _module(name="management", nameservers=[IP], source=RVIP)
        blade = Mock()
        blade.get_dns.return_value = _response(
            items=[{"domain": "example.com", "nameservers": [IP]}]
        )

        _main(module, blade, api_version="2.14")

        module.fail_json.assert_not_called()
        blade.get_network_interfaces.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False


class TestPurefbDnsRefusedReads:
    """Only "does not exist" means absent; any other answer is reported"""

    @pytest.mark.parametrize("name, source", [("cc46-dns", "cc46-vip"), (RDNS, RVIP)])
    def test_source_that_does_not_exist(self, name, source):
        module = _module(name=name, nameservers=[IP], source=source)
        blade = _array([_dns(name="management")])

        _main(module, blade)

        blade.get_network_interfaces.assert_called_once_with(names=[source])
        _no_write(blade)
        msg = module.fail_json.call_args[1]["msg"]
        assert (
            "Specified VIP {0} does not exist or is not visible to this "
            "identity.".format(source) in msg
        )
        assert "realm::name" in msg

    def test_refused_source_read_reports_the_array_message(self):
        module = _module(nameservers=[IP], source="cc46-vip")
        blade = _array([_dns(name="management")])
        blade.get_network_interfaces = Mock(
            return_value=_refused("Operation not permitted.", status_code=403)
        )

        _main(module, blade)

        _no_write(blade)
        assert module.fail_json.call_args[1]["msg"] == (
            "Failed to read network interface cc46-vip. "
            "Error: Operation not permitted."
        )

    @pytest.mark.parametrize(
        "param, label, name",
        [
            ("ca_certificate", "Certificate", "global"),
            ("ca_certificate_group", "Certificate group", "cc46-grp"),
        ],
    )
    def test_certificate_that_does_not_exist(self, param, label, name):
        """Also what an identity limited to a realm gets for an array-level one."""
        module = _module(nameservers=[DOH], **{param: name})
        blade = _array([_dns()])

        _main(module, blade)

        _no_write(blade)
        msg = module.fail_json.call_args[1]["msg"]
        assert (
            "{0} {1} does not exist or is not visible to this "
            "identity.".format(label, name) in msg
        )
        assert "realm::name" in msg

    @pytest.mark.parametrize(
        "param, kind",
        [
            ("ca_certificate", "certificate"),
            ("ca_certificate_group", "certificate group"),
        ],
    )
    def test_refused_certificate_read_reports_the_array_message(self, param, kind):
        module = _module(nameservers=[DOH], **{param: "cc46-ca"})
        blade = _array([_dns()])
        refused = Mock(
            return_value=_refused("Operation not permitted.", status_code=403)
        )
        blade.get_certificates = refused
        blade.get_certificate_groups = refused

        _main(module, blade)

        _no_write(blade)
        assert module.fail_json.call_args[1]["msg"] == (
            "Failed to read {0} cc46-ca. Error: Operation not permitted.".format(kind)
        )

    def test_refused_configuration_read_reports_the_array_message(self):
        module = _module(domain="example.net")
        blade = _array([_dns()])
        blade.get_dns = Mock(
            side_effect=[
                _response(items=[_dns()]),
                _refused("Operation not permitted.", status_code=403),
            ]
        )

        _main(module, blade)

        _no_write(blade)
        assert module.fail_json.call_args[1]["msg"] == (
            "Failed to read DNS configuration cc46-dns. "
            "Error: Operation not permitted."
        )


# ---------------- a certificate of the fleet member ----------------

MEMBER = "member-2"
NOT_IN_FLEET = "Cannot find array in fleet"
CA_READS = [
    ("ca_certificate", "get_certificates", "certificates", "Certificate"),
    (
        "ca_certificate_group",
        "get_certificate_groups",
        "groups",
        "Certificate group",
    ),
]


@pytest.mark.parametrize("param, read, held, label", CA_READS)
class TestPurefbDnsCertificateOfAFleetMember:
    """With a context the configuration is on the fleet member, and so is
    the certificate or certificate group it refers to: that is where it is
    read, from the REST version at which the read takes a context"""

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("exists", [False, True])
    def test_reference_is_read_on_the_fleet_member(
        self, param, read, held, label, exists, check_mode
    ):
        module = _module(
            check_mode=check_mode,
            nameservers=[DOH],
            context=MEMBER,
            **{param: "CC46-CA"}
        )
        configs = [_dns(nameservers=[IP])] if exists else [_dns(name="management")]
        blade = _array(configs, **{held: ["cc46-ca"]})

        _main(module, blade, api_version="2.31")

        module.fail_json.assert_not_called()
        getattr(blade, read).assert_called_once_with(
            names=["CC46-CA"], context_names=[MEMBER]
        )
        assert blade.get_dns.call_args_list[0] == call(context_names=[MEMBER])
        assert module.exit_json.call_args[1]["changed"] is True
        if check_mode:
            _no_write(blade)
            return
        write = blade.patch_dns if exists else blade.post_dns
        assert write.call_args[1]["context_names"] == [MEMBER]
        # the spelling the fleet member stores, the only one it takes
        assert write.call_args[1]["dns"][param] == {"name": "cc46-ca"}

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_reference_the_fleet_member_does_not_have_fails(
        self, param, read, held, label, check_mode
    ):
        module = _module(
            check_mode=check_mode,
            nameservers=[DOH],
            context=MEMBER,
            **{param: "cc46-ca"}
        )
        blade = _array([_dns()])

        _main(module, blade, api_version="2.31")

        module.exit_json.assert_not_called()
        assert module.fail_json.call_args[1]["msg"].startswith(
            "{0} cc46-ca does not exist or is not visible".format(label)
        )
        getattr(blade, read).assert_called_once_with(
            names=["cc46-ca"], context_names=[MEMBER]
        )
        blade.get_dns.assert_not_called()
        _no_write(blade)

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_context_outside_the_fleet_is_reported_as_that(
        self, param, read, held, label, check_mode
    ):
        """The read of the reference is the first request with the context"""
        module = _module(
            check_mode=check_mode,
            nameservers=[DOH],
            context=MEMBER,
            **{param: "cc46-ca"}
        )
        blade = _array([_dns()], **{held: ["cc46-ca"]})
        setattr(blade, read, Mock(return_value=_refused(NOT_IN_FLEET)))

        _main(module, blade, api_version="2.31")

        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg="Array {0} named in context is not in the fleet. Error: {1}".format(
                MEMBER, NOT_IN_FLEET
            )
        )
        blade.get_dns.assert_not_called()
        _no_write(blade)

    @pytest.mark.parametrize("api_version", ["2.25", "2.30"])
    @pytest.mark.parametrize("on_receiving_array", [False, True])
    def test_reference_is_not_read_where_the_read_takes_no_context(
        self, param, read, held, label, on_receiving_array, api_version
    ):
        """The array that receives the request is not asked about an object
        of the fleet member: the name goes there as given"""
        module = _module(nameservers=[DOH], context=MEMBER, **{param: "CC46-CA"})
        local = {held: ["cc46-ca"]} if on_receiving_array else {}
        blade = _array([_dns(name="management")], **local)

        _main(module, blade, api_version=api_version)

        module.fail_json.assert_not_called()
        blade.get_certificates.assert_not_called()
        blade.get_certificate_groups.assert_not_called()
        blade.get_dns.assert_called_once_with(context_names=[MEMBER])
        assert blade.post_dns.call_args[1]["context_names"] == [MEMBER]
        assert blade.post_dns.call_args[1]["dns"][param] == {"name": "CC46-CA"}

    @pytest.mark.parametrize("api_version", ["2.25", "2.30", "2.31"])
    def test_reference_is_read_as_before_without_a_context(
        self, param, read, held, label, api_version
    ):
        module = _module(nameservers=[DOH], **{param: "CC46-CA"})
        blade = _array([_dns(name="management")], **{held: ["cc46-ca"]})

        _main(module, blade, api_version=api_version)

        module.fail_json.assert_not_called()
        getattr(blade, read).assert_called_once_with(names=["CC46-CA"])
        blade.get_dns.assert_called_once_with()
        assert "context_names" not in blade.post_dns.call_args[1]
        assert blade.post_dns.call_args[1]["dns"][param] == {"name": "cc46-ca"}


# ---------------- one name per option ----------------


def _names_read(objects, kind, patterns=True):
    """A GET that reads a names query as the array does.

    A comma separates names, blanks around a name and empty names are
    ignored, and names match without regard to case. A name the array does
    not hold is a 400 "<kind> does not exist.". For network interfaces,
    certificates and certificate groups a * is a pattern, and a pattern
    without a match is a 400 "<kind> was not found."; a DNS read takes the
    * literally. A query of white space only is a 400 "Missing or invalid
    parameter.".
    """

    def get(names=None, **_kwargs):
        if names is None:
            return _response(items=list(objects))
        if not "".join(names).strip():
            return _refused("Missing or invalid parameter.")
        found = []
        for entry in names:
            for wanted in entry.split(","):
                wanted = wanted.strip().lower()
                if not wanted:
                    continue
                if patterns and "*" in wanted:
                    hits = [
                        obj
                        for obj in objects
                        if fnmatch.fnmatchcase(obj.name.lower(), wanted)
                    ]
                    if not hits:
                        return _refused("{0} was not found.".format(kind))
                else:
                    hits = [obj for obj in objects if obj.name.lower() == wanted]
                    if not hits:
                        return _refused("{0} does not exist.".format(kind))
                found.extend(hit for hit in hits if hit not in found)
        return _response(items=found)

    return Mock(side_effect=get)


def _lists_array(configs, interfaces=(), certificates=(), groups=()):
    """Blade holding the given objects, with the array's names queries."""
    blade = Mock()
    blade.get_dns = _names_read(configs, "DNS", patterns=False)
    blade.get_network_interfaces = _names_read(
        [_named(name) for name in interfaces], "Network"
    )
    blade.get_certificates = _names_read(
        [_named(name) for name in certificates], "Certificate"
    )
    blade.get_certificate_groups = _names_read(
        [_named(name) for name in groups], "Certificate group"
    )
    blade.post_dns.return_value = _response()
    blade.patch_dns.return_value = _response()
    blade.delete_dns.return_value = _response()
    return blade


def _refusal(module, blade, api_version="2.30"):
    """Run main() and return the refusal, which comes before the login."""
    get_system = Mock(return_value=blade)
    with patch(MODULE + ".AnsibleModule", return_value=module), patch(
        MODULE + ".get_system", get_system
    ), patch(MODULE + ".HAS_PYPURECLIENT", True), patch(
        MODULE + ".LooseVersion", RealLooseVersion
    ), patch(
        MODULE + ".get_rest_api_version", Mock(return_value=api_version)
    ), patch(
        MODULE + ".remove_duplicates", _dedupe
    ), patch(
        MODULE + ".get_error_message", _error_message
    ), patch(
        MODULE + ".Reference", _ref
    ), patch(
        MODULE + ".Dns", _body
    ), patch(
        MODULE + ".DnsPost", _body
    ):
        _run()
    module.exit_json.assert_not_called()
    module.fail_json.assert_called_once()
    get_system.assert_not_called()
    assert blade.mock_calls == []
    return module.fail_json.call_args[1]["msg"]


SOURCE_LISTS = ["vip1,vip2", "vip1, vip2", "vip1,", ",vip1", "vip*", "*"]
SOURCE_REFUSAL = (
    "Invalid source '{0}': the array reads a comma as a separator of names "
    "and * as a pattern, so this is not the name of one network interface."
)
NAME_LISTS = ["dns1,dns2", "dns1,", ",dns1", "realm1::dns1,realm1::dns2"]
NAME_REFUSAL = (
    "Invalid name '{0}': the array reads a comma as a separator of names, "
    "and a task manages one DNS configuration."
)
CA_LISTS = [
    ("ca_certificate", "cert1,cert2", "certificate"),
    ("ca_certificate", "cert*", "certificate"),
    ("ca_certificate_group", "group1,group2", "certificate group"),
    ("ca_certificate_group", "group*", "certificate group"),
]
CA_REFUSAL = (
    "Invalid {0} '{1}': the array reads a comma as a separator of names "
    "and * as a pattern, so this is not the name of one {2}."
)


class TestPurefbDnsOneName:
    """A value the array reads as several names is refused before the login"""

    def _array(self, *configs):
        return _lists_array(
            [_dns(name="management")] + list(configs),
            interfaces=["vip1", "vip2", "realm1::vip1", "realm1::vip2"],
            certificates=["cert1", "cert2"],
            groups=["group1", "group2"],
        )

    def test_the_mocked_reads_answer_as_the_array_does(self):
        blade = self._array(_dns(name="dns1"), _dns(name="dns2"))
        read = blade.get_network_interfaces
        assert [i.name for i in read(names=["vip1, VIP2"]).items] == ["vip1", "vip2"]
        assert [i.name for i in read(names=["vip1,"]).items] == ["vip1"]
        assert [i.name for i in read(names=["vip*"]).items] == ["vip1", "vip2"]
        assert _error_message(read(names=["vip1,vip9"])) == "Network does not exist."
        assert _error_message(read(names=["zz*"])) == "Network was not found."
        assert [i.name for i in blade.get_dns(names=["dns1,dns2"]).items] == [
            "dns1",
            "dns2",
        ]
        assert _error_message(blade.get_dns(names=["dns*"])) == "DNS does not exist."

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("source", SOURCE_LISTS)
    def test_source_list_on_an_existing_configuration(self, source, check_mode):
        module = _module(check_mode=check_mode, name="dns1", source=source)
        blade = self._array(_dns(name="dns1", source="vip1"))

        assert _refusal(module, blade) == SOURCE_REFUSAL.format(source)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("source", SOURCE_LISTS)
    def test_source_list_on_create(self, source, check_mode):
        module = _module(
            check_mode=check_mode, name="dns1", nameservers=[IP], source=source
        )

        assert _refusal(module, self._array()) == SOURCE_REFUSAL.format(source)

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_source_list_in_a_realm(self, check_mode):
        source = "realm1::vip1,realm1::vip2"
        module = _module(check_mode=check_mode, name="realm1::dns1", source=source)
        blade = self._array(_dns(name="realm1::dns1", source="realm1::vip1"))

        assert _refusal(module, blade) == SOURCE_REFUSAL.format(source)

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_source_list_with_a_context(self, check_mode):
        """The source is not read with a context, and it is still one name."""
        module = _module(
            check_mode=check_mode,
            name="dns1",
            nameservers=[IP],
            source="vip1,vip2",
            context="member-2",
        )

        assert _refusal(module, self._array()) == SOURCE_REFUSAL.format("vip1,vip2")

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("name", NAME_LISTS)
    def test_name_list(self, name, check_mode):
        module = _module(check_mode=check_mode, name=name, nameservers=[IP])
        blade = self._array(
            _dns(name="dns1"),
            _dns(name="dns2"),
            _dns(name="realm1::dns1", source="realm1::vip1"),
            _dns(name="realm1::dns2", source="realm1::vip1"),
        )

        assert _refusal(module, blade) == NAME_REFUSAL.format(name)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("param, value, label", CA_LISTS)
    def test_ca_reference_list_on_an_existing_configuration(
        self, param, value, label, check_mode
    ):
        module = _module(
            check_mode=check_mode, name="dns1", nameservers=[DOH], **{param: value}
        )
        blade = self._array(_dns(name="dns1"))

        assert _refusal(module, blade) == CA_REFUSAL.format(param, value, label)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("param, value, label", CA_LISTS)
    def test_ca_reference_list_on_create(self, param, value, label, check_mode):
        module = _module(
            check_mode=check_mode, name="dns1", nameservers=[DOH], **{param: value}
        )

        assert _refusal(module, self._array()) == CA_REFUSAL.format(param, value, label)

    @pytest.mark.parametrize("name", ["dns1,dns2", "management,dns1"])
    def test_lists_are_refused_whatever_the_rest_version(self, name):
        """Decided from the values alone, before the version is known."""
        module = _module(name=name, nameservers=[IP])
        blade = Mock()

        assert _refusal(module, blade, api_version="2.14") == NAME_REFUSAL.format(name)

    def test_the_name_is_checked_first(self):
        module = _module(name="dns1,dns2", nameservers=[IP], source="vip1,vip2")

        assert _refusal(module, self._array()) == NAME_REFUSAL.format("dns1,dns2")

    # ---------------- what is not refused ----------------

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "name, source",
        [("dns1", "vip2"), ("realm1::dns1", "realm1::vip2"), ("dns1", "VIP2")],
    )
    def test_one_source_is_read_and_sent_as_given(self, name, source, check_mode):
        module = _module(check_mode=check_mode, name=name, source=source)
        current = "realm1::vip1" if "::" in name else "vip1"
        blade = self._array(_dns(name=name, source=current))

        _main(module, blade)

        module.fail_json.assert_not_called()
        blade.get_network_interfaces.assert_called_once_with(names=[source])
        if check_mode:
            _no_write(blade)
        else:
            assert blade.patch_dns.call_args[1]["names"] == [name]
            assert blade.patch_dns.call_args[1]["dns"]["sources"] == [{"name": source}]
        assert module.exit_json.call_args[1]["changed"] is True

    def test_one_source_on_create(self):
        module = _module(name="dns1", nameservers=[IP], source="vip1")
        blade = self._array()

        _main(module, blade)

        module.fail_json.assert_not_called()
        blade.post_dns.assert_called_once_with(
            names=["dns1"],
            dns={
                "services": ["data"],
                "domain": "example.com",
                "nameservers": [IP],
                "sources": [{"name": "vip1"}],
            },
        )
        assert module.exit_json.call_args[1]["changed"] is True

    def test_empty_source_still_clears_an_array_level_source(self):
        module = _module(name="dns1", source="")
        blade = self._array(_dns(name="dns1", source="vip1"))

        _main(module, blade)

        module.fail_json.assert_not_called()
        blade.get_network_interfaces.assert_not_called()
        assert blade.patch_dns.call_args[1]["dns"]["sources"] == [{"name": ""}]
        assert module.exit_json.call_args[1]["changed"] is True

    @pytest.mark.parametrize(
        "param, name", [("ca_certificate", "CERT1"), ("ca_certificate_group", "Group2")]
    )
    def test_one_ca_reference_is_sent_in_the_stored_spelling(self, param, name):
        module = _module(name="dns1", nameservers=[DOH], **{param: name})
        blade = self._array()

        _main(module, blade)

        module.fail_json.assert_not_called()
        assert blade.post_dns.call_args[1]["dns"][param] == {"name": name.lower()}
        assert module.exit_json.call_args[1]["changed"] is True

    def test_a_pattern_character_in_name_is_left_to_the_array(self):
        """A DNS read takes * literally, so the array judges such a name."""
        module = _module(name="dns*", nameservers=[IP])
        blade = self._array(_dns(name="dns1"))

        _main(module, blade)

        module.fail_json.assert_not_called()
        assert blade.post_dns.call_args[1]["names"] == ["dns*"]

    def test_the_default_name_is_not_a_list(self):
        module = _module(name="management", domain="example.com")
        blade = self._array()

        _main(module, blade)

        module.fail_json.assert_not_called()
        _no_write(blade)
        assert module.exit_json.call_args[1]["changed"] is False

    @pytest.mark.parametrize(
        "option", ["name", "source", "ca_certificate", "ca_certificate_group"]
    )
    def test_the_option_text_states_the_rule(self, option):
        start = DOCUMENTATION.index("\n  {0}:\n".format(option))
        end = DOCUMENTATION.index("\n    type: str", start)
        text = " ".join(DOCUMENTATION[start:end].split())
        assert "comma" in text
        assert "is refused" in text
        assert ("C(*)" in text) is (option != "name")


# ---------------- white space around a source ----------------

SOURCE_BLANKS = [
    " vip1",
    "vip1 ",
    "  vip1  ",
    "\tvip1",
    "vip1\n",
    "vip1\r\n",
    " VIP1 ",
]
ONLY_BLANKS = [" ", "   ", "\t", "\n", " \t\r\n"]
BLANK_REFUSAL = (
    "Invalid source '{0}': it holds only white space and is not the name of "
    "a network interface."
)


def _source_text():
    start = DOCUMENTATION.index("\n  source:\n")
    end = DOCUMENTATION.index("\n    type: str", start)
    return " ".join(DOCUMENTATION[start:end].split())


class TestPurefbDnsSourceWhiteSpace:
    """White space around a source is no part of the name of the interface"""

    def _array(self, *configs):
        return _lists_array(
            [_dns(name="management")] + list(configs),
            interfaces=["vip1", "vip2", "realm1::vip1", "realm1::vip2"],
        )

    def test_the_mocked_read_ignores_white_space_as_the_array_does(self):
        read = self._array().get_network_interfaces
        for source in SOURCE_BLANKS:
            assert [i.name for i in read(names=[source]).items] == ["vip1"]
        for source in ONLY_BLANKS:
            assert _error_message(read(names=[source])) == (
                "Missing or invalid parameter."
            )
        assert _error_message(read(names=["vip 1"])) == "Network does not exist."

    # ---------------- an existing configuration ----------------

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("source", SOURCE_BLANKS)
    def test_the_stored_source_with_blanks_is_not_a_change(self, source, check_mode):
        module = _module(check_mode=check_mode, name="dns1", source=source)
        blade = self._array(_dns(name="dns1", source="vip1"))

        _main(module, blade)

        module.fail_json.assert_not_called()
        blade.get_network_interfaces.assert_called_once_with(names=[source.strip()])
        _no_write(blade)
        assert module.exit_json.call_args[1]["changed"] is False

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("source", [" vip2", "vip2 ", "\tvip2\n"])
    def test_another_source_is_sent_without_its_blanks(self, source, check_mode):
        module = _module(check_mode=check_mode, name="dns1", source=source)
        blade = self._array(_dns(name="dns1", source="vip1"))

        _main(module, blade)

        module.fail_json.assert_not_called()
        blade.get_network_interfaces.assert_called_once_with(names=["vip2"])
        if check_mode:
            _no_write(blade)
        else:
            blade.patch_dns.assert_called_once_with(
                names=["dns1"],
                dns={
                    "domain": "example.com",
                    "nameservers": [IP],
                    "sources": [{"name": "vip2"}],
                },
            )
        assert module.exit_json.call_args[1]["changed"] is True

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_a_first_source_is_sent_without_its_blanks(self, check_mode):
        module = _module(check_mode=check_mode, name="dns1", source=" vip1 ")
        blade = self._array(_dns(name="dns1"))

        _main(module, blade)

        module.fail_json.assert_not_called()
        blade.get_network_interfaces.assert_called_once_with(names=["vip1"])
        if check_mode:
            _no_write(blade)
        else:
            assert blade.patch_dns.call_args[1]["dns"]["sources"] == [{"name": "vip1"}]
        assert module.exit_json.call_args[1]["changed"] is True

    def test_another_change_carries_the_source_without_its_blanks(self):
        module = _module(name="dns1", domain="example.net", source=" vip1 ")
        blade = self._array(_dns(name="dns1", source="vip1"))

        _main(module, blade)

        blade.patch_dns.assert_called_once_with(
            names=["dns1"],
            dns={
                "domain": "example.net",
                "nameservers": [IP],
                "sources": [{"name": "vip1"}],
            },
        )
        assert module.exit_json.call_args[1]["changed"] is True

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "source", [" realm1::vip1", "realm1::vip1 ", "\tREALM1::VIP1\n"]
    )
    def test_the_stored_realm_source_with_blanks_is_not_a_change(
        self, source, check_mode
    ):
        module = _module(check_mode=check_mode, name="realm1::dns1", source=source)
        blade = self._array(_dns(name="realm1::dns1", source="realm1::vip1"))

        _main(module, blade)

        module.fail_json.assert_not_called()
        blade.get_network_interfaces.assert_called_once_with(names=[source.strip()])
        _no_write(blade)
        assert module.exit_json.call_args[1]["changed"] is False

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_blanks_do_not_hide_a_source_of_another_realm(self, check_mode):
        module = _module(check_mode=check_mode, name="realm1::dns1", source=" vip1 ")
        blade = self._array(_dns(name="realm1::dns1", source="realm1::vip1"))

        _main(module, blade)

        _no_write(blade)
        blade.get_network_interfaces.assert_not_called()
        assert module.fail_json.call_args[1]["msg"].startswith(
            "Source vip1 is not in realm realm1."
        )

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_absent_does_not_read_the_source(self, check_mode):
        module = _module(
            check_mode=check_mode, state="absent", name="dns1", source=" vip1 "
        )
        blade = self._array(_dns(name="dns1", source="vip1"))

        _main(module, blade)

        module.fail_json.assert_not_called()
        blade.get_network_interfaces.assert_not_called()
        if check_mode:
            _no_write(blade)
        else:
            blade.delete_dns.assert_called_once_with(names=["dns1"])
        assert module.exit_json.call_args[1]["changed"] is True

    # ---------------- create ----------------

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "name, source, sent",
        [
            ("dns1", " vip1", "vip1"),
            ("dns1", "vip1\n", "vip1"),
            ("dns1", " VIP1 ", "vip1"),
            ("realm1::dns1", " realm1::vip1 ", "realm1::vip1"),
        ],
    )
    def test_create_sends_the_source_without_its_blanks(
        self, name, source, sent, check_mode
    ):
        module = _module(
            check_mode=check_mode, name=name, nameservers=[IP], source=source
        )
        blade = self._array()

        _main(module, blade)

        module.fail_json.assert_not_called()
        blade.get_network_interfaces.assert_called_once_with(names=[source.strip()])
        if check_mode:
            _no_write(blade)
        else:
            blade.post_dns.assert_called_once_with(
                names=[name],
                dns={
                    "services": ["data"],
                    "domain": "example.com",
                    "nameservers": [IP],
                    "sources": [{"name": sent}],
                },
            )
        assert module.exit_json.call_args[1]["changed"] is True

    def test_create_with_a_context_sends_the_source_without_its_blanks(self):
        """The source is not read with a context, and is still one name."""
        module = _module(
            name="dns1", nameservers=[IP], source=" vip9 ", context="member-2"
        )
        blade = self._array()

        _main(module, blade)

        module.fail_json.assert_not_called()
        blade.get_network_interfaces.assert_not_called()
        assert blade.post_dns.call_args[1]["dns"]["sources"] == [{"name": "vip9"}]
        assert blade.post_dns.call_args[1]["context_names"] == ["member-2"]

    # ---------------- white space only ----------------

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("source", ONLY_BLANKS)
    def test_white_space_only_on_an_existing_configuration(self, source, check_mode):
        module = _module(check_mode=check_mode, name="dns1", source=source)
        blade = self._array(_dns(name="dns1", source="vip1"))

        assert _refusal(module, blade) == BLANK_REFUSAL.format(source)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("source", ONLY_BLANKS)
    def test_white_space_only_on_create(self, source, check_mode):
        module = _module(
            check_mode=check_mode, name="dns1", nameservers=[IP], source=source
        )

        assert _refusal(module, self._array()) == BLANK_REFUSAL.format(source)

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_white_space_only_in_a_realm_is_not_an_empty_source(self, check_mode):
        module = _module(check_mode=check_mode, name="realm1::dns1", source="  ")
        blade = self._array(_dns(name="realm1::dns1", source="realm1::vip1"))

        assert _refusal(module, blade) == BLANK_REFUSAL.format("  ")

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_white_space_only_with_a_context(self, check_mode):
        module = _module(
            check_mode=check_mode,
            name="dns1",
            nameservers=[IP],
            source=" ",
            context="member-2",
        )

        assert _refusal(module, self._array()) == BLANK_REFUSAL.format(" ")

    def test_white_space_only_is_refused_whatever_the_rest_version(self):
        """Decided from the value alone, before the version is known."""
        module = _module(name="management", nameservers=[IP], source=" ")

        assert _refusal(module, Mock(), api_version="2.14") == BLANK_REFUSAL.format(" ")

    def test_a_list_as_name_is_refused_first(self):
        module = _module(name="dns1,dns2", nameservers=[IP], source=" ")

        assert _refusal(module, self._array()) == NAME_REFUSAL.format("dns1,dns2")

    # ---------------- what stays as it was ----------------

    @pytest.mark.parametrize("source", [" vip1,vip2 ", " vip* ", "vip1 , "])
    def test_a_list_or_pattern_with_blanks_is_still_refused(self, source):
        module = _module(name="dns1", source=source)
        blade = self._array(_dns(name="dns1", source="vip1"))

        assert _refusal(module, blade) == SOURCE_REFUSAL.format(source)

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_a_blank_inside_the_name_is_left_to_the_array(self, check_mode):
        module = _module(check_mode=check_mode, name="dns1", source="vip 1")
        blade = self._array(_dns(name="dns1", source="vip1"))

        _main(module, blade)

        blade.get_network_interfaces.assert_called_once_with(names=["vip 1"])
        _no_write(blade)
        assert module.fail_json.call_args[1]["msg"].startswith(
            "Specified VIP vip 1 does not exist"
        )

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_an_unknown_source_with_blanks_is_reported_by_its_name(self, check_mode):
        module = _module(check_mode=check_mode, name="dns1", source=" vip9 ")
        blade = self._array(_dns(name="dns1", source="vip1"))

        _main(module, blade)

        _no_write(blade)
        assert module.fail_json.call_args[1]["msg"].startswith(
            "Specified VIP vip9 does not exist"
        )

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_an_empty_source_still_clears_an_array_level_source(self, check_mode):
        module = _module(check_mode=check_mode, name="dns1", source="")
        blade = self._array(_dns(name="dns1", source="vip1"))

        _main(module, blade)

        module.fail_json.assert_not_called()
        blade.get_network_interfaces.assert_not_called()
        if check_mode:
            _no_write(blade)
        else:
            assert blade.patch_dns.call_args[1]["dns"]["sources"] == [{"name": ""}]
        assert module.exit_json.call_args[1]["changed"] is True

    def test_an_empty_source_in_a_realm_keeps_its_own_refusal(self):
        module = _module(name="realm1::dns1", source="")
        blade = self._array(_dns(name="realm1::dns1", source="realm1::vip1"))

        _main(module, blade)

        _no_write(blade)
        assert "cannot be left without a source" in module.fail_json.call_args[1]["msg"]

    def test_no_source_sends_none(self):
        module = _module(name="dns1", domain="example.net")
        blade = self._array(_dns(name="dns1", source="vip1"))

        _main(module, blade)

        module.fail_json.assert_not_called()
        blade.get_network_interfaces.assert_not_called()
        assert blade.patch_dns.call_args[1]["dns"] == {
            "domain": "example.net",
            "nameservers": [IP],
        }

    # ---------------- the option text ----------------

    def test_the_option_text_states_the_white_space_rule(self):
        text = _source_text()
        assert "White space around the name is ignored" in text
        assert "A value of white space only is refused" in text

    def test_the_option_text_names_both_services_of_an_array_level_source(self):
        text = _source_text()
        assert (
            "The network interface of an array-level configuration has the "
            "C(data) or the C(egress-only) service."
        ) in text
        assert "must have" not in text
        assert "I(data)" not in text


# ---------------- white space around the name of a configuration ----------------

NAME_BLANKS = [" dns1", "dns1 ", "  dns1  ", "\tdns1", "dns1\n", "dns1\r\n", " DNS1 "]
NAME_BLANK_REFUSAL = (
    "Invalid name '{0}': it holds only white space and is not the name of a "
    "DNS configuration."
)


def _option_text(option):
    start = DOCUMENTATION.index("\n  {0}:\n".format(option))
    end = DOCUMENTATION.index("\n    type: str", start)
    return " ".join(DOCUMENTATION[start:end].split())


class TestPurefbDnsNameWhiteSpace:
    """White space around the name is no part of the name of a configuration"""

    def _array(self, *configs):
        return _lists_array(
            [_dns(name="management")] + list(configs),
            interfaces=["vip1", "realm1::vip1"],
        )

    def test_the_mocked_read_ignores_white_space_as_the_array_does(self):
        read = self._array(_dns(name="dns1")).get_dns
        for name in NAME_BLANKS:
            assert [i.name for i in read(names=[name]).items] == ["dns1"]
        for name in ONLY_BLANKS:
            assert _error_message(read(names=[name])) == (
                "Missing or invalid parameter."
            )
        assert _error_message(read(names=["dns 1"])) == "DNS does not exist."

    # ---------------- an existing configuration ----------------

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("name", NAME_BLANKS)
    def test_the_stored_name_with_blanks_is_the_same_configuration(
        self, name, check_mode
    ):
        module = _module(check_mode=check_mode, name=name)
        blade = self._array(_dns(name="dns1"))

        _main(module, blade)

        module.fail_json.assert_not_called()
        _no_write(blade)
        assert module.exit_json.call_args[1]["changed"] is False

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("name", [" dns1", "dns1\n", "\tDNS1 "])
    def test_a_change_goes_to_the_configuration_under_its_name(self, name, check_mode):
        module = _module(check_mode=check_mode, name=name, domain="example.net")
        blade = self._array(_dns(name="dns1"))

        _main(module, blade)

        module.fail_json.assert_not_called()
        blade.post_dns.assert_not_called()
        assert blade.get_dns.call_args_list == [call(), call(names=["dns1"])]
        if check_mode:
            _no_write(blade)
        else:
            blade.patch_dns.assert_called_once_with(
                names=["dns1"], dns={"domain": "example.net", "nameservers": [IP]}
            )
        assert module.exit_json.call_args[1]["changed"] is True

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "name", [" realm1::dns1", "realm1::dns1 ", "\tREALM1::DNS1\n"]
    )
    def test_the_realm_is_read_from_the_name_without_its_blanks(self, name, check_mode):
        module = _module(check_mode=check_mode, name=name, source="realm1::vip1")
        blade = self._array(_dns(name="realm1::dns1", source="realm1::vip1"))

        _main(module, blade)

        module.fail_json.assert_not_called()
        _no_write(blade)
        assert module.exit_json.call_args[1]["changed"] is False

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("name", [" dns1 ", "dns1\n"])
    def test_absent_deletes_the_configuration_under_its_name(self, name, check_mode):
        module = _module(check_mode=check_mode, state="absent", name=name)
        blade = self._array(_dns(name="dns1"))

        _main(module, blade)

        module.fail_json.assert_not_called()
        if check_mode:
            _no_write(blade)
        else:
            blade.delete_dns.assert_called_once_with(names=["dns1"])
        assert module.exit_json.call_args[1]["changed"] is True

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_the_management_configuration_with_blanks_is_not_deleted(self, check_mode):
        module = _module(check_mode=check_mode, state="absent", name=" management ")
        blade = self._array()

        _main(module, blade)

        _no_write(blade)
        module.exit_json.assert_not_called()
        assert module.fail_json.call_args[1]["msg"] == (
            "Management DNS configuration cannot be deleted"
        )

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_the_management_configuration_with_blanks_is_not_created(self, check_mode):
        module = _module(check_mode=check_mode, name=" MANAGEMENT\n", nameservers=[IP])
        blade = self._array()

        _main(module, blade)

        module.fail_json.assert_not_called()
        _no_write(blade)
        assert module.exit_json.call_args[1]["changed"] is False

    # ---------------- create ----------------

    @pytest.mark.parametrize(
        "name, sent",
        [
            (" dns1", "dns1"),
            ("dns1\n", "dns1"),
            (" Dns1 ", "Dns1"),
            (" realm1::dns1 ", "realm1::dns1"),
        ],
    )
    def test_create_sends_the_name_without_its_blanks(self, name, sent):
        source = "realm1::vip1" if "::" in name else None
        module = _module(name=name, nameservers=[IP], source=source)
        blade = self._array()

        _main(module, blade)

        module.fail_json.assert_not_called()
        assert blade.post_dns.call_args[1]["names"] == [sent]
        assert module.exit_json.call_args[1]["changed"] is True

    def test_create_with_a_context_sends_the_name_without_its_blanks(self):
        module = _module(name=" dns1 ", nameservers=[IP], context="member-2")
        blade = self._array()

        _main(module, blade)

        module.fail_json.assert_not_called()
        assert blade.post_dns.call_args[1]["names"] == ["dns1"]
        assert blade.post_dns.call_args[1]["context_names"] == ["member-2"]

    # ---------------- white space only ----------------

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("name", ONLY_BLANKS)
    def test_white_space_only_is_refused(self, name, check_mode):
        module = _module(check_mode=check_mode, name=name, nameservers=[IP])
        blade = self._array(_dns(name="dns1"))

        assert _refusal(module, blade) == NAME_BLANK_REFUSAL.format(name)

    def test_white_space_only_with_a_context(self):
        module = _module(name=" ", nameservers=[IP], context="member-2")

        assert _refusal(module, self._array()) == NAME_BLANK_REFUSAL.format(" ")

    def test_white_space_only_is_refused_whatever_the_rest_version(self):
        """Decided from the value alone, before the version is known."""
        module = _module(name=" ", domain="example.com", nameservers=[IP])

        assert _refusal(module, Mock(), api_version="2.14") == (
            NAME_BLANK_REFUSAL.format(" ")
        )

    def test_the_name_is_judged_before_the_source(self):
        module = _module(name=" ", nameservers=[IP], source=" ")

        assert _refusal(module, self._array()) == NAME_BLANK_REFUSAL.format(" ")

    # ---------------- what stays as it was ----------------

    @pytest.mark.parametrize("name", [" dns1,dns2 ", "dns1 , "])
    def test_a_list_with_blanks_is_still_refused(self, name):
        module = _module(name=name, nameservers=[IP])
        blade = self._array(_dns(name="dns1"), _dns(name="dns2"))

        assert _refusal(module, blade) == NAME_REFUSAL.format(name)

    @pytest.mark.parametrize("name", ["dns 1", ""])
    def test_a_blank_inside_the_name_and_an_empty_name_are_left_to_the_array(
        self, name
    ):
        module = _module(name=name, nameservers=[IP])
        blade = self._array(_dns(name="dns1"))

        _main(module, blade)

        module.fail_json.assert_not_called()
        assert blade.post_dns.call_args[1]["names"] == [name]

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_absent_of_a_name_the_array_does_not_hold_is_no_change(self, check_mode):
        module = _module(check_mode=check_mode, state="absent", name=" dns9 ")
        blade = self._array(_dns(name="dns1"))

        _main(module, blade)

        module.fail_json.assert_not_called()
        _no_write(blade)
        assert module.exit_json.call_args[1]["changed"] is False

    def test_the_option_text_states_the_white_space_rule(self):
        text = _option_text("name")
        assert "White space around the name is ignored" in text
        assert "A value of white space only is refused" in text


# ---------------- white space around a certificate or certificate group ----------------

CA_OPTIONS = [
    ("ca_certificate", "cert", "certificate", "Certificate"),
    ("ca_certificate_group", "group", "certificate group", "Certificate group"),
]
CA_BLANKS = [" {0}1", "{0}1 ", "  {0}1  ", "\t{0}1", "{0}1\n", "{0}1\r\n"]
CA_BLANK_REFUSAL = (
    "Invalid {0} '{1}': it holds only white space and is not the name of a {2}."
)


class TestPurefbDnsCaWhiteSpace:
    """White space around a CA reference is no part of the name it holds"""

    def _array(self, *configs):
        return _lists_array(
            [_dns(name="management")] + list(configs),
            interfaces=["realm1::vip1"],
            certificates=["cert1", "cert2", "realm1::cert1"],
            groups=["group1", "group2", "realm1::group1"],
        )

    def _read(self, blade, param):
        if param == "ca_certificate":
            return blade.get_certificates
        return blade.get_certificate_groups

    @pytest.mark.parametrize("param, stem, kind, label", CA_OPTIONS)
    def test_the_mocked_reads_ignore_white_space_as_the_array_does(
        self, param, stem, kind, label
    ):
        read = self._read(self._array(), param)
        for value in CA_BLANKS:
            assert [i.name for i in read(names=[value.format(stem)]).items] == [
                stem + "1"
            ]
        for value in ONLY_BLANKS:
            assert _error_message(read(names=[value])) == (
                "Missing or invalid parameter."
            )
        assert _error_message(read(names=[stem + " 1"])) == (
            "{0} does not exist.".format(label)
        )

    # ---------------- an existing configuration ----------------

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("value", CA_BLANKS + [" {0}1 ".upper()])
    @pytest.mark.parametrize("param, stem, kind, label", CA_OPTIONS)
    def test_the_stored_reference_with_blanks_is_not_a_change(
        self, param, stem, kind, label, value, check_mode
    ):
        wanted = value.replace("{0}", stem).replace("{0}".upper(), stem.upper())
        module = _module(
            check_mode=check_mode, name="dns1", nameservers=[DOH], **{param: wanted}
        )
        blade = self._array(_dns(name="dns1", nameservers=[DOH], **{param: stem + "1"}))

        _main(module, blade)

        module.fail_json.assert_not_called()
        self._read(blade, param).assert_called_once_with(names=[wanted.strip()])
        _no_write(blade)
        assert module.exit_json.call_args[1]["changed"] is False

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("value", [" {0}2", "{0}2\n", "\t{1}2 "])
    @pytest.mark.parametrize("param, stem, kind, label", CA_OPTIONS)
    def test_another_reference_is_sent_under_the_stored_name(
        self, param, stem, kind, label, value, check_mode
    ):
        wanted = value.format(stem, stem.upper())
        module = _module(
            check_mode=check_mode, name="dns1", nameservers=[DOH], **{param: wanted}
        )
        blade = self._array(_dns(name="dns1", nameservers=[DOH], **{param: stem + "1"}))

        _main(module, blade)

        module.fail_json.assert_not_called()
        self._read(blade, param).assert_called_once_with(names=[wanted.strip()])
        if check_mode:
            _no_write(blade)
        else:
            blade.patch_dns.assert_called_once_with(
                names=["dns1"],
                dns={
                    "domain": "example.com",
                    "nameservers": [DOH],
                    param: {"name": stem + "2"},
                },
            )
        assert module.exit_json.call_args[1]["changed"] is True

    @pytest.mark.parametrize("param, stem, kind, label", CA_OPTIONS)
    def test_another_change_carries_the_reference_without_its_blanks(
        self, param, stem, kind, label
    ):
        module = _module(
            name="dns1",
            domain="example.net",
            nameservers=[DOH],
            **{param: " {0}1 ".format(stem)}
        )
        blade = self._array(_dns(name="dns1", nameservers=[DOH], **{param: stem + "1"}))

        _main(module, blade)

        blade.patch_dns.assert_called_once_with(
            names=["dns1"],
            dns={
                "domain": "example.net",
                "nameservers": [DOH],
                param: {"name": stem + "1"},
            },
        )

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "value", [" realm1::{0}1", "realm1::{0}1 ", "\tREALM1::{0}1\n"]
    )
    @pytest.mark.parametrize("param, stem, kind, label", CA_OPTIONS)
    def test_the_stored_realm_reference_with_blanks_is_not_a_change(
        self, param, stem, kind, label, value, check_mode
    ):
        module = _module(
            check_mode=check_mode,
            name="realm1::dns1",
            nameservers=[DOH],
            **{param: value.format(stem)}
        )
        blade = self._array(
            _dns(
                name="realm1::dns1",
                source="realm1::vip1",
                nameservers=[DOH],
                **{param: "realm1::{0}1".format(stem)}
            )
        )

        _main(module, blade)

        module.fail_json.assert_not_called()
        _no_write(blade)
        assert module.exit_json.call_args[1]["changed"] is False

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("param, stem, kind, label", CA_OPTIONS)
    def test_blanks_do_not_hide_a_reference_of_another_realm(
        self, param, stem, kind, label, check_mode
    ):
        module = _module(
            check_mode=check_mode,
            name="realm1::dns1",
            nameservers=[DOH],
            **{param: " {0}1 ".format(stem)}
        )
        blade = self._array(
            _dns(name="realm1::dns1", source="realm1::vip1", nameservers=[DOH])
        )

        _main(module, blade)

        _no_write(blade)
        self._read(blade, param).assert_not_called()
        assert module.fail_json.call_args[1]["msg"].startswith(
            "{0} {1}1 is not in realm realm1.".format(param, stem)
        )

    # ---------------- create ----------------

    @pytest.mark.parametrize("value", [" {0}1", "{0}1\n", " {1}1 "])
    @pytest.mark.parametrize("param, stem, kind, label", CA_OPTIONS)
    def test_create_sends_the_stored_name(self, param, stem, kind, label, value):
        module = _module(
            name="dns1", nameservers=[DOH], **{param: value.format(stem, stem.upper())}
        )
        blade = self._array()

        _main(module, blade)

        module.fail_json.assert_not_called()
        blade.post_dns.assert_called_once_with(
            names=["dns1"],
            dns={
                "services": ["data"],
                "domain": "example.com",
                "nameservers": [DOH],
                param: {"name": stem + "1"},
            },
        )

    @pytest.mark.parametrize("param, stem, kind, label", CA_OPTIONS)
    def test_create_with_a_context_sends_the_reference_without_its_blanks(
        self, param, stem, kind, label
    ):
        """With a context the name is the fleet member's, and is still one name."""
        module = _module(
            name="dns1",
            nameservers=[DOH],
            context="member-2",
            **{param: " {0}1 ".format(stem.upper())}
        )
        blade = self._array()

        _main(module, blade)

        module.fail_json.assert_not_called()
        assert blade.post_dns.call_args[1]["dns"][param] == {"name": stem.upper() + "1"}
        assert blade.post_dns.call_args[1]["context_names"] == ["member-2"]

    # ---------------- white space only ----------------

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("value", ONLY_BLANKS)
    @pytest.mark.parametrize("param, stem, kind, label", CA_OPTIONS)
    def test_white_space_only_is_refused(
        self, param, stem, kind, label, value, check_mode
    ):
        module = _module(
            check_mode=check_mode, name="dns1", nameservers=[DOH], **{param: value}
        )
        blade = self._array(_dns(name="dns1", nameservers=[DOH]))

        assert _refusal(module, blade) == CA_BLANK_REFUSAL.format(param, value, kind)

    @pytest.mark.parametrize("param, stem, kind, label", CA_OPTIONS)
    def test_white_space_only_is_refused_whatever_the_rest_version(
        self, param, stem, kind, label
    ):
        """Decided from the value alone, before the version is known."""
        module = _module(name="management", nameservers=[IP], **{param: " "})

        assert _refusal(module, Mock(), api_version="2.14") == (
            CA_BLANK_REFUSAL.format(param, " ", kind)
        )

    # ---------------- what stays as it was ----------------

    @pytest.mark.parametrize("value", [" {0}1,{0}2 ", " {0}* "])
    @pytest.mark.parametrize("param, stem, kind, label", CA_OPTIONS)
    def test_a_list_or_pattern_with_blanks_is_still_refused(
        self, param, stem, kind, label, value
    ):
        wanted = value.format(stem)
        module = _module(name="dns1", nameservers=[DOH], **{param: wanted})

        assert _refusal(module, self._array()) == CA_REFUSAL.format(param, wanted, kind)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("param, stem, kind, label", CA_OPTIONS)
    def test_a_blank_inside_the_name_is_left_to_the_array(
        self, param, stem, kind, label, check_mode
    ):
        wanted = stem + " 1"
        module = _module(
            check_mode=check_mode, name="dns1", nameservers=[DOH], **{param: wanted}
        )
        blade = self._array(_dns(name="dns1", nameservers=[DOH]))

        _main(module, blade)

        self._read(blade, param).assert_called_once_with(names=[wanted])
        _no_write(blade)
        assert module.fail_json.call_args[1]["msg"].startswith(
            "{0} {1} does not exist".format(label, wanted)
        )

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("param, stem, kind, label", CA_OPTIONS)
    def test_an_unknown_reference_with_blanks_is_reported_by_its_name(
        self, param, stem, kind, label, check_mode
    ):
        module = _module(
            check_mode=check_mode,
            name="dns1",
            nameservers=[DOH],
            **{param: " {0}9 ".format(stem)}
        )
        blade = self._array(_dns(name="dns1", nameservers=[DOH]))

        _main(module, blade)

        _no_write(blade)
        assert module.fail_json.call_args[1]["msg"].startswith(
            "{0} {1}9 does not exist".format(label, stem)
        )

    @pytest.mark.parametrize("param, stem, kind, label", CA_OPTIONS)
    def test_an_empty_reference_is_no_reference(self, param, stem, kind, label):
        module = _module(name="dns1", domain="example.net", **{param: ""})
        blade = self._array(_dns(name="dns1"))

        _main(module, blade)

        module.fail_json.assert_not_called()
        self._read(blade, param).assert_not_called()
        blade.patch_dns.assert_called_once_with(
            names=["dns1"], dns={"domain": "example.net", "nameservers": [IP]}
        )

    @pytest.mark.parametrize("param, stem, kind, label", CA_OPTIONS)
    def test_the_option_text_states_the_white_space_rule(
        self, param, stem, kind, label
    ):
        text = _option_text(param)
        assert "White space around the name is ignored" in text
        assert "A value of white space only is refused" in text


# ---------------- state=absent ----------------

NOTHING_REMOVED = " No DNS configuration has such a name, so nothing is removed."
# One name with a comma before or after it: state=absent takes it for that
# name, so it is the name of a configuration
STRAY_COMMA_NAMES = ["dns1,", ",dns1", "dns1 , "]
NO_CONFIGURATION = [
    (name, NAME_REFUSAL)
    for name in NAME_LISTS + ["management,dns1", " dns1,dns2 "]
    if name not in STRAY_COMMA_NAMES
] + [(name, NAME_BLANK_REFUSAL) for name in ONLY_BLANKS]
# Values of the options that decide nothing for a delete: lists, patterns,
# white space only, objects the array does not hold, and plain names.
ABSENT_OPTIONS = [
    {"source": "vip1,vip2"},
    {"source": "vip*"},
    {"source": " "},
    {"source": " \t\r\n"},
    {"source": "vip9"},
    {"source": " vip1 "},
    {"source": "vip1"},
    {"source": ""},
    {"source": "realm1::vip1"},
    {"ca_certificate": "cert1,cert2"},
    {"ca_certificate": "cert*"},
    {"ca_certificate": " "},
    {"ca_certificate": "\t"},
    {"ca_certificate": "cert9"},
    {"ca_certificate": " cert1 "},
    {"ca_certificate_group": "group1,group2"},
    {"ca_certificate_group": "group*"},
    {"ca_certificate_group": "   "},
    {"ca_certificate_group": "group9"},
    {"nameservers": [IP, DOH]},
    {"nameservers": ["https://dns.example.com/dns-query"]},
    {"service": "management"},
    {"domain": None},
]


def _no_such_name(module, blade, api_version="2.30"):
    """Run main() for a state=absent task whose name no configuration can
    have. It ends without a change before the login. Returns the warning."""
    get_system = Mock(return_value=blade)
    with patch(MODULE + ".AnsibleModule", return_value=module), patch(
        MODULE + ".get_system", get_system
    ), patch(MODULE + ".HAS_PYPURECLIENT", True), patch(
        MODULE + ".LooseVersion", RealLooseVersion
    ), patch(
        MODULE + ".get_rest_api_version", Mock(return_value=api_version)
    ), patch(
        MODULE + ".remove_duplicates", _dedupe
    ), patch(
        MODULE + ".get_error_message", _error_message
    ), patch(
        MODULE + ".Reference", _ref
    ), patch(
        MODULE + ".Dns", _body
    ), patch(
        MODULE + ".DnsPost", _body
    ):
        _run()
    module.fail_json.assert_not_called()
    module.exit_json.assert_called_once_with(changed=False)
    get_system.assert_not_called()
    assert blade.mock_calls == []
    module.warn.assert_called_once()
    return module.warn.call_args[0][0]


def _no_option_read(blade):
    blade.get_network_interfaces.assert_not_called()
    blade.get_certificates.assert_not_called()
    blade.get_certificate_groups.assert_not_called()


class TestPurefbDnsAbsent:
    """state=absent fails only when the array refuses a read or the delete"""

    def _array(self):
        return _lists_array(
            [
                _dns(name="management"),
                _dns(name="dns1", source="vip1"),
                _dns(name="dns2"),
                _dns(name="realm1::dns1", source="realm1::vip1"),
            ],
            interfaces=["vip1", "vip2", "realm1::vip1"],
            certificates=["cert1", "cert2"],
            groups=["group1", "group2"],
        )

    # ---------------- a name no configuration can have ----------------

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("name, reason", NO_CONFIGURATION)
    def test_a_name_of_no_configuration_is_no_change(self, name, reason, check_mode):
        module = _module(check_mode=check_mode, state="absent", name=name)

        warning = _no_such_name(module, self._array())

        assert warning == reason.format(name) + NOTHING_REMOVED

    @pytest.mark.parametrize("name, reason", NO_CONFIGURATION)
    def test_a_name_of_no_configuration_with_a_context(self, name, reason):
        module = _module(state="absent", name=name, context="member-2")

        warning = _no_such_name(module, self._array())

        assert warning == reason.format(name) + NOTHING_REMOVED

    @pytest.mark.parametrize("name", ["dns1,dns2", "management,dns1", " "])
    def test_a_name_of_no_configuration_whatever_the_rest_version(self, name):
        """Decided from the name alone, before the version is known."""
        module = _module(state="absent", name=name)

        _no_such_name(module, Mock(), api_version="2.14")

    @pytest.mark.parametrize("options", ABSENT_OPTIONS)
    @pytest.mark.parametrize("name", ["dns1,dns2", " "])
    def test_a_name_of_no_configuration_whatever_the_other_options(self, name, options):
        module = _module(state="absent", name=name, **options)

        _no_such_name(module, self._array())

    # ---------------- the options decide nothing for a delete ----------------

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("options", ABSENT_OPTIONS)
    def test_the_configuration_is_deleted_whatever_the_options(
        self, options, check_mode
    ):
        module = _module(check_mode=check_mode, state="absent", name="dns1", **options)
        blade = self._array()

        _main(module, blade)

        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        _no_option_read(blade)
        blade.post_dns.assert_not_called()
        blade.patch_dns.assert_not_called()
        if check_mode:
            blade.delete_dns.assert_not_called()
        else:
            blade.delete_dns.assert_called_once_with(names=["dns1"])
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("options", ABSENT_OPTIONS)
    def test_a_configuration_the_array_does_not_hold_is_no_change(
        self, options, check_mode
    ):
        module = _module(check_mode=check_mode, state="absent", name="dns9", **options)
        blade = self._array()

        _main(module, blade)

        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        _no_option_read(blade)
        _no_write(blade)
        module.exit_json.assert_called_once_with(changed=False)

    @pytest.mark.parametrize("options", ABSENT_OPTIONS)
    def test_the_configuration_of_a_realm_is_deleted_whatever_the_options(
        self, options
    ):
        """The options are not held to the realm of the configuration."""
        module = _module(state="absent", name=" Realm1::DNS1 ", **options)
        blade = self._array()

        _main(module, blade)

        module.fail_json.assert_not_called()
        _no_option_read(blade)
        blade.delete_dns.assert_called_once_with(names=["realm1::dns1"])
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("options", ABSENT_OPTIONS)
    def test_the_configuration_is_deleted_with_a_context(self, options):
        module = _module(state="absent", name="dns1", context="member-2", **options)
        blade = self._array()

        _main(module, blade)

        module.fail_json.assert_not_called()
        _no_option_read(blade)
        blade.delete_dns.assert_called_once_with(
            names=["dns1"], context_names=["member-2"]
        )
        module.exit_json.assert_called_once_with(changed=True)

    # ---------------- what still fails ----------------

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("name", ["dns1", "dns9"])
    def test_a_refused_read_of_the_configurations_fails(self, name, check_mode):
        """The array did not say whether it holds the configuration."""
        module = _module(check_mode=check_mode, state="absent", name=name)
        blade = self._array()
        blade.get_dns = Mock(return_value=_refused("Operation not permitted.", 403))

        _main(module, blade)

        _no_write(blade)
        module.exit_json.assert_not_called()
        assert module.fail_json.call_args[1]["msg"] == (
            "Failed to read DNS configurations. Error: Operation not permitted."
        )

    def test_a_refused_delete_fails(self):
        module = _module(state="absent", name="dns1", source=" ")
        blade = self._array()
        blade.delete_dns.return_value = _refused("Operation not permitted.")

        _main(module, blade)

        blade.delete_dns.assert_called_once_with(names=["dns1"])
        module.exit_json.assert_not_called()
        assert module.fail_json.call_args[1]["msg"] == (
            "Failed to delete DNS configuration dns1. Error: Operation not permitted."
        )

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("name", ["management", "MANAGEMENT", " management\n"])
    @pytest.mark.parametrize("options", [{}, {"source": " "}, {"ca_certificate": ","}])
    def test_the_management_configuration_is_not_deleted(
        self, options, name, check_mode
    ):
        module = _module(check_mode=check_mode, state="absent", name=name, **options)
        blade = self._array()

        _main(module, blade)

        _no_write(blade)
        module.exit_json.assert_not_called()
        assert module.fail_json.call_args[1]["msg"] == (
            "Management DNS configuration cannot be deleted"
        )

    # ---------------- state=present keeps its refusals ----------------

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "options, refusal",
        [
            ({"name": "dns1,dns2"}, NAME_REFUSAL.format("dns1,dns2")),
            ({"name": " "}, NAME_BLANK_REFUSAL.format(" ")),
            ({"source": "vip1,vip2"}, SOURCE_REFUSAL.format("vip1,vip2")),
            ({"source": " "}, BLANK_REFUSAL.format(" ")),
            (
                {"ca_certificate": "cert*"},
                CA_REFUSAL.format("ca_certificate", "cert*", "certificate"),
            ),
            (
                {"ca_certificate_group": " "},
                CA_BLANK_REFUSAL.format(
                    "ca_certificate_group", " ", "certificate group"
                ),
            ),
        ],
    )
    def test_present_refuses_before_the_login(self, options, refusal, check_mode):
        params = dict({"name": "dns1", "nameservers": [DOH]}, **options)
        module = _module(check_mode=check_mode, **params)

        assert _refusal(module, self._array()) == refusal
        module.warn.assert_not_called()

    def test_present_still_reads_the_source(self):
        module = _module(name="dns1", source="vip9")
        blade = self._array()

        _main(module, blade)

        blade.get_network_interfaces.assert_called_once_with(names=["vip9"])
        _no_write(blade)
        assert module.fail_json.call_args[1]["msg"].startswith(
            "Specified VIP vip9 does not exist"
        )

    # ---------------- the option text ----------------

    def test_the_state_text_says_what_absent_uses(self):
        text = _option_text("state")
        assert "With C(absent) only I(name) and I(context) are used" in text
        assert "not read or checked" in text

    def test_the_name_text_says_what_each_state_does(self):
        text = _option_text("name")
        assert "is refused with I(state=present)" in text
        assert "with I(state=absent) such a name reports no change" in text
        assert "nothing is removed" in text
