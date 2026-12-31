# Copyright: (c) 2026, Everpure Ansible Team <pure-ansible-team@everpuredata.com>
# GNU General Public License v3.0+ (see COPYING.GPLv3 or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Unit tests for the purefb_network module."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import re
import sys
from unittest.mock import MagicMock, Mock, patch

import pytest

# Mock external dependencies before importing module
sys.modules["pypureclient"] = MagicMock()
sys.modules["pypureclient.flashblade"] = MagicMock()
sys.modules["urllib3"] = MagicMock()
sys.modules["distro"] = MagicMock()
sys.modules["grp"] = MagicMock()
sys.modules["fcntl"] = MagicMock()
sys.modules["pwd"] = MagicMock()
sys.modules["syslog"] = MagicMock()
sys.modules["tty"] = MagicMock()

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

from plugins.modules.purefb_network import (  # noqa: E402
    _attached_server_name,
    _server_in_sync,
    create_iface,
    delete_iface,
    get_iface,
    main,
    modify_iface,
)

MODULE_PATH = "plugins.modules.purefb_network"


def _version(value):
    """Comparable stand-in for LooseVersion (module_utils is mocked)."""
    return tuple(int(part) for part in value.split("."))


def _module(**overrides):
    params = {
        "name": "vip1",
        "state": "present",
        "address": "10.0.0.10",
        "services": None,
        "itype": "vip",
        "attached_server": None,
        "rdma_enabled": None,
    }
    params.update(overrides)
    module = Mock()
    module.params = params
    module.check_mode = False
    module.fail_json = Mock(side_effect=SystemExit)
    module.exit_json = Mock(side_effect=SystemExit)
    return module


def _iface(address="10.0.0.10", attached="_array_server", services=None, rdma=True):
    """An interface shaped like a GET result on a REST 2.28+ array.

    ``spec`` matters: the real NetworkInterface raises AttributeError for
    anything outside its field set, and there is no singular
    ``attached_server`` field. Using a bare Mock here would hide that.
    """
    iface = Mock(
        spec=[
            "name",
            "address",
            "services",
            "type",
            "attached_servers",
            "rdma_enabled",
        ]
    )
    iface.name = "vip1"
    iface.address = address
    iface.services = ["data"] if services is None else services
    iface.type = "vip"
    iface.rdma_enabled = rdma
    if attached is None:
        iface.attached_servers = []
    else:
        ref = Mock(spec=["name"])
        ref.name = attached
        iface.attached_servers = [ref]
    return iface


def _old_iface(address="10.0.0.10"):
    """An interface from an array below REST 2.28: no rdma_enabled field."""
    iface = Mock(spec=["name", "address", "services", "type", "attached_servers"])
    iface.name = "vip1"
    iface.address = address
    iface.services = ["data"]
    iface.type = "vip"
    iface.attached_servers = []
    return iface


def _blade(status_code=200):
    blade = Mock()
    response = Mock()
    response.status_code = status_code
    response.items = []
    for call in (
        "get_network_interfaces",
        "post_network_interfaces",
        "patch_network_interfaces",
        "delete_network_interfaces",
    ):
        getattr(blade, call).return_value = response
    return blade


def _run(func, module, blade):
    try:
        func(module, blade)
    except SystemExit:
        pass


class TestAttachedServerName:
    def test_reads_the_name_out_of_the_list(self):
        assert _attached_server_name(_iface(attached="fred")) == "fred"

    def test_none_when_no_server_attached(self):
        assert _attached_server_name(_iface(attached=None)) is None

    def test_none_when_the_field_is_absent(self):
        assert _attached_server_name(Mock(spec=["name"])) is None


class TestServerInSync:
    def test_same_name_is_in_sync(self):
        assert _server_in_sync("fred", "fred", ["data"])

    def test_different_name_is_not(self):
        assert not _server_in_sync("fred", "_array_server", ["data"])

    def test_detach_with_nothing_attached_is_in_sync(self):
        assert _server_in_sync("", None, ["replication"])

    def test_detach_from_default_server_on_data_is_in_sync(self):
        """PATCH [] on a data VIP comes straight back as _array_server."""
        assert _server_in_sync("", "_array_server", ["data"])

    def test_detach_from_default_server_on_sts_is_in_sync(self):
        assert _server_in_sync("", "_array_server", ["sts"])

    def test_detach_from_a_named_server_on_data_is_not(self):
        assert not _server_in_sync("", "fred", ["data"])

    def test_detach_when_moving_to_egress_only_is_in_sync(self):
        """The array detaches on the services change itself."""
        assert _server_in_sync("", "_array_server", ["egress-only"])
        assert _server_in_sync("", "fred", ["egress-only"])

    def test_detach_from_default_server_on_replication_is_not(self):
        assert not _server_in_sync("", "_array_server", ["replication"])


class TestCreateIface:
    @patch(MODULE_PATH + ".NetworkInterface")
    def test_defaults_to_data_with_nothing_else_set(self, mock_ni):
        """Omitted services means data; unset options are not sent so the
        array defaults (RDMA on, _array_server) apply."""
        module = _module()
        blade = _blade()
        _run(create_iface, module, blade)
        mock_ni.assert_called_once_with(
            address="10.0.0.10", services=["data"], type="vip"
        )
        blade.post_network_interfaces.assert_called_once()
        module.exit_json.assert_called_once_with(changed=True)

    @patch(MODULE_PATH + ".NetworkInterface")
    def test_attached_server_is_sent_as_a_list_of_references(self, mock_ni):
        """The API field is attached_servers, plural, and a list."""
        module = _module(attached_server="realm-1::server-1")
        blade = _blade()
        _run(create_iface, module, blade)
        assert mock_ni.call_args[1]["attached_servers"] == [
            {"name": "realm-1::server-1"}
        ]
        module.exit_json.assert_called_once_with(changed=True)

    @patch(MODULE_PATH + ".NetworkInterface")
    def test_empty_attached_server_is_not_sent(self, mock_ni):
        """'' is the array default on create, so nothing is sent for it."""
        module = _module(attached_server="", services="egress-only")
        blade = _blade()
        _run(create_iface, module, blade)
        assert "attached_servers" not in mock_ni.call_args[1]
        assert mock_ni.call_args[1]["services"] == ["egress-only"]

    @patch(MODULE_PATH + ".NetworkInterface")
    def test_rdma_enabled_false_is_sent(self, mock_ni):
        module = _module(services="data", rdma_enabled=False)
        blade = _blade()
        _run(create_iface, module, blade)
        assert mock_ni.call_args[1]["rdma_enabled"] is False

    @patch(MODULE_PATH + ".NetworkInterface")
    def test_sts_service_is_sent(self, mock_ni):
        module = _module(services="sts")
        blade = _blade()
        _run(create_iface, module, blade)
        assert mock_ni.call_args[1]["services"] == ["sts"]
        assert "rdma_enabled" not in mock_ni.call_args[1]

    @patch(MODULE_PATH + ".NetworkInterface")
    def test_check_mode_makes_no_call(self, mock_ni):
        module = _module(attached_server="fred")
        module.check_mode = True
        blade = _blade()
        _run(create_iface, module, blade)
        blade.post_network_interfaces.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    @patch(MODULE_PATH + ".get_error_message")
    @patch(MODULE_PATH + ".NetworkInterface")
    def test_fails_on_error_response(self, mock_ni, mock_gem):
        mock_gem.return_value = "boom"
        module = _module()
        blade = _blade(status_code=400)
        _run(create_iface, module, blade)
        module.fail_json.assert_called_once()
        assert "creation failed" in module.fail_json.call_args[1]["msg"]


class TestModifyIface:
    @patch(MODULE_PATH + ".get_iface")
    def test_no_change_when_nothing_differs(self, mock_get):
        mock_get.return_value = _iface()
        module = _module(services="data", attached_server="_array_server")
        blade = _blade()
        _run(modify_iface, module, blade)
        blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @patch(MODULE_PATH + ".get_iface")
    def test_omitted_options_change_nothing(self, mock_get):
        """A task with only name and address leaves services, server and
        RDMA alone, whatever they are."""
        mock_get.return_value = _iface(
            attached="fred", services=["replication"], rdma=False
        )
        module = _module()
        blade = _blade()
        _run(modify_iface, module, blade)
        blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @patch(MODULE_PATH + ".get_iface")
    def test_attached_server_already_correct_is_not_a_change(self, mock_get):
        """Re-running an unchanged task must not report changed."""
        mock_get.return_value = _iface(attached="fred")
        module = _module(attached_server="fred")
        blade = _blade()
        _run(modify_iface, module, blade)
        blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @patch(MODULE_PATH + ".NetworkInterfacePatch")
    @patch(MODULE_PATH + ".get_iface")
    def test_moves_to_a_different_server(self, mock_get, mock_patch):
        mock_get.return_value = _iface(attached="_array_server")
        module = _module(attached_server="fred")
        blade = _blade()
        _run(modify_iface, module, blade)
        mock_patch.assert_called_once_with(attached_servers=[{"name": "fred"}])
        blade.patch_network_interfaces.assert_called_once()
        module.exit_json.assert_called_once_with(changed=True)

    @patch(MODULE_PATH + ".NetworkInterfacePatch")
    @patch(MODULE_PATH + ".get_iface")
    def test_attaches_when_nothing_is_attached_yet(self, mock_get, mock_patch):
        mock_get.return_value = _iface(attached=None)
        module = _module(attached_server="fred")
        blade = _blade()
        _run(modify_iface, module, blade)
        mock_patch.assert_called_once_with(attached_servers=[{"name": "fred"}])
        module.exit_json.assert_called_once_with(changed=True)

    @patch(MODULE_PATH + ".NetworkInterfacePatch")
    @patch(MODULE_PATH + ".get_iface")
    def test_detach_sends_an_empty_list(self, mock_get, mock_patch):
        mock_get.return_value = _iface(attached="fred")
        module = _module(attached_server="")
        blade = _blade()
        _run(modify_iface, module, blade)
        mock_patch.assert_called_once_with(attached_servers=[])
        module.exit_json.assert_called_once_with(changed=True)

    @patch(MODULE_PATH + ".get_iface")
    def test_detach_from_default_server_on_data_is_not_a_change(self, mock_get):
        """The array would hand _array_server straight back."""
        mock_get.return_value = _iface(attached="_array_server")
        module = _module(attached_server="")
        blade = _blade()
        _run(modify_iface, module, blade)
        blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @patch(MODULE_PATH + ".get_iface")
    def test_detach_from_default_server_on_sts_is_not_a_change(self, mock_get):
        mock_get.return_value = _iface(
            attached="_array_server", services=["sts"], rdma=False
        )
        module = _module(services="sts", attached_server="")
        blade = _blade()
        _run(modify_iface, module, blade)
        blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @patch(MODULE_PATH + ".NetworkInterfacePatch")
    @patch(MODULE_PATH + ".get_iface")
    def test_address_change_alone(self, mock_get, mock_patch):
        mock_get.return_value = _iface(address="10.0.0.9")
        module = _module(address="10.0.0.10")
        blade = _blade()
        _run(modify_iface, module, blade)
        mock_patch.assert_called_once_with(address="10.0.0.10")
        module.exit_json.assert_called_once_with(changed=True)

    @patch(MODULE_PATH + ".LooseVersion", _version)
    @patch(MODULE_PATH + ".NetworkInterfacePatch")
    @patch(MODULE_PATH + ".get_iface")
    def test_services_change_is_applied(self, mock_get, mock_patch):
        """The shipped module ignored a services change on an existing VIP.

        The interface has no server, so the same request names the default
        server for its new service."""
        mock_get.return_value = _iface(
            attached=None, services=["egress-only"], rdma=False
        )
        module = _module(services="data")
        blade = _blade()
        try:
            modify_iface(module, blade, "2.30")
        except SystemExit:
            pass
        mock_patch.assert_called_once_with(
            services=["data"], attached_servers=[{"name": "_array_server"}]
        )
        module.exit_json.assert_called_once_with(changed=True)

    @patch(MODULE_PATH + ".NetworkInterfacePatch")
    @patch(MODULE_PATH + ".get_iface")
    def test_leaving_data_with_rdma_on_disables_rdma_in_the_same_patch(
        self, mock_get, mock_patch
    ):
        """The array rejects the services change otherwise."""
        mock_get.return_value = _iface(rdma=True)
        module = _module(services="egress-only")
        blade = _blade()
        _run(modify_iface, module, blade)
        mock_patch.assert_called_once_with(services=["egress-only"], rdma_enabled=False)
        module.exit_json.assert_called_once_with(changed=True)

    @patch(MODULE_PATH + ".NetworkInterfacePatch")
    @patch(MODULE_PATH + ".get_iface")
    def test_leaving_data_with_rdma_off_sends_services_only(self, mock_get, mock_patch):
        mock_get.return_value = _iface(rdma=False)
        module = _module(services="egress-only")
        blade = _blade()
        _run(modify_iface, module, blade)
        mock_patch.assert_called_once_with(services=["egress-only"])

    @patch(MODULE_PATH + ".NetworkInterfacePatch")
    @patch(MODULE_PATH + ".get_iface")
    def test_leaving_data_on_an_old_array_never_mentions_rdma(
        self, mock_get, mock_patch
    ):
        """Below REST 2.28 the model has no rdma_enabled; sending one would
        be rejected."""
        mock_get.return_value = _old_iface()
        module = _module(services="replication")
        blade = _blade()
        _run(modify_iface, module, blade)
        mock_patch.assert_called_once_with(services=["replication"])

    @patch(MODULE_PATH + ".NetworkInterfacePatch")
    @patch(MODULE_PATH + ".get_iface")
    def test_leaving_data_for_egress_only_does_not_also_detach(
        self, mock_get, mock_patch
    ):
        """attached_server '' with egress-only: the array detaches itself."""
        mock_get.return_value = _iface(attached="_array_server", rdma=True)
        module = _module(services="egress-only", attached_server="")
        blade = _blade()
        _run(modify_iface, module, blade)
        mock_patch.assert_called_once_with(services=["egress-only"], rdma_enabled=False)

    @patch(MODULE_PATH + ".NetworkInterfacePatch")
    @patch(MODULE_PATH + ".get_iface")
    def test_rdma_toggle(self, mock_get, mock_patch):
        mock_get.return_value = _iface(rdma=True)
        module = _module(rdma_enabled=False)
        blade = _blade()
        _run(modify_iface, module, blade)
        mock_patch.assert_called_once_with(rdma_enabled=False)
        module.exit_json.assert_called_once_with(changed=True)

    @patch(MODULE_PATH + ".get_iface")
    def test_rdma_already_set_is_not_a_change(self, mock_get):
        mock_get.return_value = _iface(rdma=False)
        module = _module(rdma_enabled=False)
        blade = _blade()
        _run(modify_iface, module, blade)
        blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @patch(MODULE_PATH + ".get_iface")
    def test_rdma_true_on_a_non_data_interface_is_refused(self, mock_get):
        """services omitted, so the current (egress-only) service decides."""
        mock_get.return_value = _iface(
            attached=None, services=["egress-only"], rdma=False
        )
        module = _module(rdma_enabled=True)
        blade = _blade()
        _run(modify_iface, module, blade)
        module.fail_json.assert_called_once()
        assert "data service" in module.fail_json.call_args[1]["msg"]
        blade.patch_network_interfaces.assert_not_called()

    @patch(MODULE_PATH + ".NetworkInterfacePatch")
    @patch(MODULE_PATH + ".get_iface")
    def test_everything_changes_in_one_patch(self, mock_get, mock_patch):
        mock_get.return_value = _iface(
            address="10.0.0.9", attached=None, services=["egress-only"], rdma=False
        )
        module = _module(
            address="10.0.0.10",
            services="data",
            attached_server="fred",
            rdma_enabled=True,
        )
        blade = _blade()
        _run(modify_iface, module, blade)
        assert blade.patch_network_interfaces.call_count == 1
        mock_patch.assert_called_once_with(
            address="10.0.0.10",
            services=["data"],
            rdma_enabled=True,
            attached_servers=[{"name": "fred"}],
        )
        module.exit_json.assert_called_once_with(changed=True)

    @patch(MODULE_PATH + ".get_iface")
    def test_omitting_attached_server_never_detaches(self, mock_get):
        """An unset option must not strip the interface's current server."""
        mock_get.return_value = _iface(attached="fred")
        module = _module(attached_server=None)
        blade = _blade()
        _run(modify_iface, module, blade)
        blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @patch(MODULE_PATH + ".NetworkInterfacePatch")
    @patch(MODULE_PATH + ".get_iface")
    def test_check_mode_reports_change_without_patching(self, mock_get, mock_patch):
        mock_get.return_value = _iface(attached="_array_server")
        module = _module(attached_server="fred", rdma_enabled=False)
        module.check_mode = True
        blade = _blade()
        _run(modify_iface, module, blade)
        blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    @patch(MODULE_PATH + ".get_error_message")
    @patch(MODULE_PATH + ".NetworkInterfacePatch")
    @patch(MODULE_PATH + ".get_iface")
    def test_fails_on_error_response(self, mock_get, mock_patch, mock_gem):
        mock_gem.return_value = "boom"
        mock_get.return_value = _iface(rdma=True)
        module = _module(rdma_enabled=False)
        blade = _blade(status_code=400)
        _run(modify_iface, module, blade)
        module.fail_json.assert_called_once()
        assert "boom" in module.fail_json.call_args[1]["msg"]


class TestDeleteIface:
    def test_deletes(self):
        module = _module()
        blade = _blade()
        _run(delete_iface, module, blade)
        blade.delete_network_interfaces.assert_called_once_with(names=["vip1"])
        module.exit_json.assert_called_once_with(changed=True)

    def test_check_mode_makes_no_call(self):
        module = _module()
        module.check_mode = True
        blade = _blade()
        _run(delete_iface, module, blade)
        blade.delete_network_interfaces.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)


@patch(MODULE_PATH + ".LooseVersion", _version)
@patch(MODULE_PATH + ".delete_iface")
@patch(MODULE_PATH + ".modify_iface")
@patch(MODULE_PATH + ".create_iface")
@patch(MODULE_PATH + ".get_iface")
@patch(MODULE_PATH + ".get_rest_api_version")
@patch(MODULE_PATH + ".get_system")
@patch(MODULE_PATH + ".AnsibleModule")
class TestMain:
    """Version gates, option checks and dispatch."""

    def _setup(self, mock_am, mock_gs, mock_ver, mock_get, version, iface, **params):
        module = _module(**params)
        mock_am.return_value = module
        mock_gs.return_value = _blade()
        mock_ver.return_value = version
        mock_get.return_value = iface
        return module

    def _main(self):
        try:
            main()
        except SystemExit:
            pass

    @pytest.mark.parametrize(
        "params,version,option",
        [
            ({"attached_server": ""}, "2.15", "attached_server"),
            ({"attached_server": "fred"}, "2.15", "attached_server"),
            ({"services": "sts"}, "2.16", "services sts"),
            ({"services": "egress-only"}, "2.18", "services egress-only"),
            ({"rdma_enabled": False}, "2.27", "rdma_enabled"),
        ],
    )
    def test_option_below_its_rest_version_fails(
        self,
        mock_am,
        mock_gs,
        mock_ver,
        mock_get,
        mock_create,
        mock_modify,
        mock_delete,
        params,
        version,
        option,
    ):
        module = self._setup(
            mock_am, mock_gs, mock_ver, mock_get, version, None, **params
        )
        self._main()
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert option in msg and version in msg
        mock_create.assert_not_called()

    @pytest.mark.parametrize(
        "params,version",
        [
            ({"attached_server": ""}, "2.16"),
            ({"services": "sts"}, "2.17"),
            ({"services": "egress-only"}, "2.19"),
            ({"rdma_enabled": True, "services": "data"}, "2.28"),
            ({"rdma_enabled": True}, "2.30"),
        ],
    )
    def test_option_at_its_rest_version_creates(
        self,
        mock_am,
        mock_gs,
        mock_ver,
        mock_get,
        mock_create,
        mock_modify,
        mock_delete,
        params,
        version,
    ):
        module = self._setup(
            mock_am, mock_gs, mock_ver, mock_get, version, None, **params
        )
        self._main()
        module.fail_json.assert_not_called()
        mock_create.assert_called_once()

    @pytest.mark.parametrize(
        "params,text",
        [
            ({"rdma_enabled": True, "services": "egress-only"}, "data service"),
            ({"rdma_enabled": True, "services": "sts"}, "data service"),
            ({"rdma_enabled": True, "services": "replication"}, "data service"),
            ({"services": "egress-only", "attached_server": "fred"}, "egress-only"),
            ({"services": "sts", "attached_server": "fred"}, "_array_server"),
        ],
    )
    def test_combinations_the_array_rejects_fail_early(
        self,
        mock_am,
        mock_gs,
        mock_ver,
        mock_get,
        mock_create,
        mock_modify,
        mock_delete,
        params,
        text,
    ):
        module = self._setup(
            mock_am, mock_gs, mock_ver, mock_get, "2.30", None, **params
        )
        self._main()
        module.fail_json.assert_called_once()
        assert text in module.fail_json.call_args[1]["msg"]
        mock_create.assert_not_called()

    def test_sts_with_the_default_server_is_allowed(
        self,
        mock_am,
        mock_gs,
        mock_ver,
        mock_get,
        mock_create,
        mock_modify,
        mock_delete,
    ):
        module = self._setup(
            mock_am,
            mock_gs,
            mock_ver,
            mock_get,
            "2.30",
            None,
            services="sts",
            attached_server="_array_server",
        )
        self._main()
        module.fail_json.assert_not_called()
        mock_create.assert_called_once()

    def test_existing_interface_is_modified(
        self,
        mock_am,
        mock_gs,
        mock_ver,
        mock_get,
        mock_create,
        mock_modify,
        mock_delete,
    ):
        self._setup(mock_am, mock_gs, mock_ver, mock_get, "2.30", _iface())
        self._main()
        mock_modify.assert_called_once()
        mock_create.assert_not_called()

    def test_modify_is_given_the_rest_version_of_the_array(
        self,
        mock_am,
        mock_gs,
        mock_ver,
        mock_get,
        mock_create,
        mock_modify,
        mock_delete,
    ):
        module = self._setup(mock_am, mock_gs, mock_ver, mock_get, "2.30", _iface())
        self._main()
        mock_modify.assert_called_once_with(module, mock_gs.return_value, "2.30")

    def test_absent_deletes_an_existing_interface(
        self,
        mock_am,
        mock_gs,
        mock_ver,
        mock_get,
        mock_create,
        mock_modify,
        mock_delete,
    ):
        self._setup(
            mock_am, mock_gs, mock_ver, mock_get, "2.30", _iface(), state="absent"
        )
        self._main()
        mock_delete.assert_called_once()

    def test_absent_without_interface_is_unchanged(
        self,
        mock_am,
        mock_gs,
        mock_ver,
        mock_get,
        mock_create,
        mock_modify,
        mock_delete,
    ):
        """No version gate applies to absent, even with options set."""
        module = self._setup(
            mock_am,
            mock_gs,
            mock_ver,
            mock_get,
            "2.15",
            None,
            state="absent",
            rdma_enabled=True,
        )
        self._main()
        module.exit_json.assert_called_once_with(changed=False)
        module.fail_json.assert_not_called()
        mock_delete.assert_not_called()


# ---------------------------------------------------------------------------
# Interfaces in a realm, checked reads and the name of one interface
# ---------------------------------------------------------------------------


def _message(res):
    """Stand-in for get_error_message (module_utils is mocked)."""
    return res.errors[0].message


def _error(text):
    """An error answer of the array: HTTP 400 and one message."""
    res = Mock()
    res.status_code = 400
    res.errors = [Mock(message=text)]
    return res


def _found(*names):
    """A 200 answer that holds one object per name."""
    res = Mock()
    res.status_code = 200
    res.items = []
    for name in names:
        item = Mock(spec=["name"])
        item.name = name
        res.items.append(item)
    return res


def _realm_iface(
    name="tenant1::vip1",
    address="10.0.0.10",
    attached="tenant1::srv1",
    services=None,
    rdma=False,
):
    """An interface in a realm as the array returns it: the name and the
    attached server both carry the realm."""
    iface = Mock(
        spec=[
            "name",
            "realms",
            "address",
            "services",
            "type",
            "attached_servers",
            "rdma_enabled",
        ]
    )
    iface.name = name
    realm = Mock(spec=["name"])
    realm.name = name.rpartition("::")[0]
    iface.realms = [realm]
    iface.address = address
    iface.services = ["data"] if services is None else services
    iface.type = "vip"
    iface.rdma_enabled = rdma
    if attached is None:
        iface.attached_servers = []
    else:
        ref = Mock(spec=["name"])
        ref.name = attached
        iface.attached_servers = [ref]
    return iface


def _server_blade(*existing):
    """A blade that holds the given servers and answers a look-up as the
    array does: the stored names, or "Server does not exist."."""
    blade = _blade()
    known = dict((name.lower(), name) for name in existing)

    def get_servers(names):
        if [name for name in names if name.lower() not in known]:
            return _error("Server does not exist.")
        return _found(*[known[name.lower()] for name in names])

    blade.get_servers.side_effect = get_servers
    return blade


def test_server_name_in_another_case_is_in_sync():
    """The array matches a server name without regard to case."""
    assert _server_in_sync("TENANT1::srv1", "tenant1::srv1", ["data"])
    assert _server_in_sync("Fred", "fred", ["replication"])


@patch(MODULE_PATH + ".get_error_message", _message)
class TestGetIface:
    def test_returns_the_interface_of_that_name(self):
        module = _module()
        blade = _blade()
        blade.get_network_interfaces.return_value = _found("vip1")
        assert get_iface(module, blade).name == "vip1"
        blade.get_network_interfaces.assert_called_once_with(names=["vip1"])

    def test_name_in_another_case_is_the_same_interface(self):
        """The array answers with the name as it holds it."""
        module = _module(name="TENANT1::vip1")
        blade = _blade()
        blade.get_network_interfaces.return_value = _found("tenant1::vip1")
        assert get_iface(module, blade).name == "tenant1::vip1"

    def test_does_not_exist_is_absent(self):
        module = _module(name="tenant1::vip1")
        blade = _blade()
        blade.get_network_interfaces.return_value = _error("Network does not exist.")
        assert get_iface(module, blade) is None
        module.fail_json.assert_not_called()

    def test_answer_without_items_is_absent(self):
        module = _module()
        blade = _blade()
        blade.get_network_interfaces.return_value = _found()
        assert get_iface(module, blade) is None
        module.fail_json.assert_not_called()

    def test_refused_read_fails_with_the_message_of_the_array(self):
        module = _module()
        blade = _blade()
        blade.get_network_interfaces.return_value = _error("Operation not permitted.")
        with pytest.raises(SystemExit):
            get_iface(module, blade)
        msg = module.fail_json.call_args[1]["msg"]
        assert "Operation not permitted." in msg
        assert "vip1" in msg

    def test_answer_with_interfaces_of_another_name_fails(self):
        """None of them is the interface the task names."""
        module = _module()
        blade = _blade()
        blade.get_network_interfaces.return_value = _found("vip10", "vip11")
        with pytest.raises(SystemExit):
            get_iface(module, blade)
        assert "vip10" in module.fail_json.call_args[1]["msg"]


@patch(MODULE_PATH + ".get_error_message", _message)
@patch(MODULE_PATH + ".NetworkInterfacePatch")
@patch(MODULE_PATH + ".get_iface")
class TestModifyRealmServer:
    """attached_server on an interface in a realm."""

    def test_bare_name_of_the_attached_server_is_not_a_change(
        self, mock_get, mock_patch
    ):
        """The array holds the server of a realm interface as realm::server."""
        mock_get.return_value = _realm_iface()
        module = _module(name="tenant1::vip1", attached_server="srv1")
        blade = _server_blade("tenant1::srv1", "srv1")
        _run(modify_iface, module, blade)
        blade.patch_network_interfaces.assert_not_called()
        blade.get_servers.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_bare_name_of_another_server_is_sent_with_the_realm(
        self, mock_get, mock_patch
    ):
        mock_get.return_value = _realm_iface()
        module = _module(name="tenant1::vip1", attached_server="srv2")
        blade = _server_blade("tenant1::srv1", "tenant1::srv2", "srv2")
        _run(modify_iface, module, blade)
        mock_patch.assert_called_once_with(attached_servers=[{"name": "tenant1::srv2"}])
        blade.get_servers.assert_called_once_with(names=["tenant1::srv2"])
        module.exit_json.assert_called_once_with(changed=True)

    def test_realm_is_the_one_of_the_name_the_array_holds(self, mock_get, mock_patch):
        mock_get.return_value = _realm_iface()
        module = _module(name="TENANT1::vip1", attached_server="srv1")
        blade = _server_blade("tenant1::srv1")
        _run(modify_iface, module, blade)
        blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_qualified_name_in_another_case_is_not_a_change(self, mock_get, mock_patch):
        mock_get.return_value = _realm_iface()
        module = _module(name="tenant1::vip1", attached_server="TENANT1::SRV1")
        blade = _server_blade("tenant1::srv1")
        _run(modify_iface, module, blade)
        blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_array_level_name_in_another_case_is_not_a_change(
        self, mock_get, mock_patch
    ):
        mock_get.return_value = _iface(attached="fred")
        module = _module(attached_server="FRED")
        blade = _server_blade("fred")
        _run(modify_iface, module, blade)
        blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_array_level_bare_name_is_sent_as_given(self, mock_get, mock_patch):
        """Nothing is completed for an interface outside of a realm."""
        mock_get.return_value = _iface(attached="_array_server")
        module = _module(attached_server="fred")
        blade = _server_blade("fred", "tenant1::fred")
        _run(modify_iface, module, blade)
        mock_patch.assert_called_once_with(attached_servers=[{"name": "fred"}])
        module.exit_json.assert_called_once_with(changed=True)

    def test_default_server_is_never_completed_with_the_realm(
        self, mock_get, mock_patch
    ):
        """The array reads _array_server as the array-level server whatever
        the interface, and main() refuses it for an interface in a realm."""
        mock_get.return_value = _realm_iface()
        module = _module(name="tenant1::vip1", attached_server="_array_server")
        blade = _server_blade("_array_server", "tenant1::srv1")
        _run(modify_iface, module, blade)
        blade.get_servers.assert_called_once_with(names=["_array_server"])
        mock_patch.assert_called_once_with(attached_servers=[{"name": "_array_server"}])

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_server_that_does_not_exist_fails_before_the_request(
        self, mock_get, mock_patch, check_mode
    ):
        """A bare name is not looked up at array level."""
        mock_get.return_value = _realm_iface()
        module = _module(name="tenant1::vip1", attached_server="srv9")
        module.check_mode = check_mode
        blade = _server_blade("tenant1::srv1", "srv9")
        _run(modify_iface, module, blade)
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "tenant1::srv9" in msg
        assert "does not exist" in msg
        assert "attached_server srv9 was looked up as tenant1::srv9" in msg
        blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_not_called()

    def test_array_level_server_that_does_not_exist_fails_in_check_mode(
        self, mock_get, mock_patch
    ):
        mock_get.return_value = _iface(attached="_array_server")
        module = _module(attached_server="fred")
        module.check_mode = True
        blade = _server_blade("_array_server")
        _run(modify_iface, module, blade)
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "fred" in msg
        assert "looked up as" not in msg
        module.exit_json.assert_not_called()

    def test_lookup_answered_with_other_servers_fails(self, mock_get, mock_patch):
        """The array reads a comma as a separator of names; no server has
        the name given."""
        mock_get.return_value = _iface(attached="_array_server")
        module = _module(attached_server="fred,barney")
        blade = _blade()
        blade.get_servers.return_value = _found("fred", "barney")
        _run(modify_iface, module, blade)
        module.fail_json.assert_called_once()
        blade.patch_network_interfaces.assert_not_called()

    def test_lookup_the_array_refuses_is_left_to_the_request(
        self, mock_get, mock_patch
    ):
        mock_get.return_value = _realm_iface()
        module = _module(name="tenant1::vip1", attached_server="tenant1::srv2")
        blade = _blade()
        blade.get_servers.return_value = _error("Operation not permitted.")
        _run(modify_iface, module, blade)
        mock_patch.assert_called_once_with(attached_servers=[{"name": "tenant1::srv2"}])
        module.exit_json.assert_called_once_with(changed=True)

    def test_no_lookup_when_no_server_is_attached(self, mock_get, mock_patch):
        mock_get.return_value = _iface(attached="fred")
        module = _module(attached_server="")
        blade = _server_blade("fred")
        _run(modify_iface, module, blade)
        mock_patch.assert_called_once_with(attached_servers=[])
        blade.get_servers.assert_not_called()

    def test_refused_request_says_how_the_server_was_looked_up(
        self, mock_get, mock_patch
    ):
        mock_get.return_value = _realm_iface()
        module = _module(name="tenant1::vip1", attached_server="srv2")
        blade = _server_blade("tenant1::srv2")
        blade.patch_network_interfaces.return_value = _error("Operation not permitted.")
        _run(modify_iface, module, blade)
        msg = module.fail_json.call_args[1]["msg"]
        assert "Operation not permitted." in msg
        assert "attached_server srv2 was looked up as tenant1::srv2" in msg

    def test_refused_request_for_a_qualified_server_adds_nothing(
        self, mock_get, mock_patch
    ):
        mock_get.return_value = _realm_iface()
        module = _module(name="tenant1::vip1", attached_server="tenant1::srv2")
        blade = _server_blade("tenant1::srv2")
        blade.patch_network_interfaces.return_value = _error("Operation not permitted.")
        _run(modify_iface, module, blade)
        msg = module.fail_json.call_args[1]["msg"]
        assert msg.endswith("Error: Operation not permitted.")


@patch(MODULE_PATH + ".get_error_message", _message)
class TestRealmDataInterfaceNeedsAServer:
    """A data interface in a realm has no default server."""

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "params",
        [
            {},
            {"services": "data"},
            {"attached_server": ""},
            {"services": "data", "attached_server": ""},
        ],
    )
    @patch(MODULE_PATH + ".NetworkInterface")
    def test_create_without_a_server_is_refused(self, mock_ni, check_mode, params):
        module = _module(name="tenant1::vip1", **params)
        module.check_mode = check_mode
        blade = _blade()
        _run(create_iface, module, blade)
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "tenant1::vip1" in msg
        assert "a server of realm tenant1" in msg
        assert "egress-only" in msg
        blade.post_network_interfaces.assert_not_called()
        module.exit_json.assert_not_called()

    @patch(MODULE_PATH + ".NetworkInterface")
    def test_create_egress_only_without_a_server_is_sent(self, mock_ni):
        module = _module(name="tenant1::vip1", services="egress-only")
        blade = _blade()
        _run(create_iface, module, blade)
        module.fail_json.assert_not_called()
        assert "attached_servers" not in mock_ni.call_args[1]
        assert blade.post_network_interfaces.call_args[1]["names"] == ["tenant1::vip1"]
        module.exit_json.assert_called_once_with(changed=True)

    @patch(MODULE_PATH + ".NetworkInterface")
    def test_create_with_a_bare_server_sends_it_with_the_realm(self, mock_ni):
        module = _module(name="tenant1::vip1", attached_server="srv1")
        blade = _server_blade("tenant1::srv1", "srv1")
        _run(create_iface, module, blade)
        assert mock_ni.call_args[1]["attached_servers"] == [{"name": "tenant1::srv1"}]
        blade.get_servers.assert_called_once_with(names=["tenant1::srv1"])
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("check_mode", [True, False])
    @patch(MODULE_PATH + ".NetworkInterface")
    def test_create_with_a_server_that_does_not_exist_fails(self, mock_ni, check_mode):
        module = _module(name="tenant1::vip1", attached_server="srv9")
        module.check_mode = check_mode
        blade = _server_blade("tenant1::srv1", "srv9")
        _run(create_iface, module, blade)
        module.fail_json.assert_called_once()
        assert "tenant1::srv9" in module.fail_json.call_args[1]["msg"]
        blade.post_network_interfaces.assert_not_called()
        module.exit_json.assert_not_called()

    @patch(MODULE_PATH + ".NetworkInterface")
    def test_refused_create_says_how_the_server_was_looked_up(self, mock_ni):
        module = _module(name="tenant1::vip1", attached_server="srv1")
        blade = _server_blade("tenant1::srv1")
        blade.post_network_interfaces.return_value = _error("No matching subnet found.")
        _run(create_iface, module, blade)
        msg = module.fail_json.call_args[1]["msg"]
        assert "No matching subnet found." in msg
        assert "attached_server srv1 was looked up as tenant1::srv1" in msg

    @patch(MODULE_PATH + ".NetworkInterface")
    def test_array_level_create_without_a_server_is_sent(self, mock_ni):
        """The array hands an array-level data interface to _array_server."""
        module = _module()
        blade = _blade()
        _run(create_iface, module, blade)
        module.fail_json.assert_not_called()
        blade.get_servers.assert_not_called()
        blade.post_network_interfaces.assert_called_once()
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("check_mode", [True, False])
    @patch(MODULE_PATH + ".NetworkInterfacePatch")
    @patch(MODULE_PATH + ".get_iface")
    def test_detach_on_a_data_interface_is_refused(
        self, mock_get, mock_patch, check_mode
    ):
        mock_get.return_value = _realm_iface()
        module = _module(name="tenant1::vip1", attached_server="")
        module.check_mode = check_mode
        blade = _blade()
        _run(modify_iface, module, blade)
        module.fail_json.assert_called_once()
        assert "a server of realm tenant1" in module.fail_json.call_args[1]["msg"]
        blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("server", [None, ""])
    @patch(MODULE_PATH + ".NetworkInterfacePatch")
    @patch(MODULE_PATH + ".get_iface")
    def test_switch_to_data_without_a_server_is_refused(
        self, mock_get, mock_patch, server, check_mode
    ):
        mock_get.return_value = _realm_iface(attached=None, services=["egress-only"])
        module = _module(name="tenant1::vip1", services="data", attached_server=server)
        module.check_mode = check_mode
        blade = _blade()
        _run(modify_iface, module, blade)
        module.fail_json.assert_called_once()
        assert "egress-only" in module.fail_json.call_args[1]["msg"]
        blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_not_called()

    @patch(MODULE_PATH + ".NetworkInterfacePatch")
    @patch(MODULE_PATH + ".get_iface")
    def test_switch_to_data_with_a_server_is_one_patch(self, mock_get, mock_patch):
        mock_get.return_value = _realm_iface(attached=None, services=["egress-only"])
        module = _module(name="tenant1::vip1", services="data", attached_server="srv1")
        blade = _server_blade("tenant1::srv1")
        _run(modify_iface, module, blade)
        mock_patch.assert_called_once_with(
            services=["data"], attached_servers=[{"name": "tenant1::srv1"}]
        )
        module.exit_json.assert_called_once_with(changed=True)

    @patch(MODULE_PATH + ".NetworkInterfacePatch")
    @patch(MODULE_PATH + ".get_iface")
    def test_switch_to_egress_only_is_sent(self, mock_get, mock_patch):
        """The array detaches the server with the services change."""
        mock_get.return_value = _realm_iface()
        module = _module(
            name="tenant1::vip1", services="egress-only", attached_server=""
        )
        blade = _blade()
        _run(modify_iface, module, blade)
        module.fail_json.assert_not_called()
        mock_patch.assert_called_once_with(services=["egress-only"])

    @patch(MODULE_PATH + ".NetworkInterfacePatch")
    @patch(MODULE_PATH + ".get_iface")
    def test_other_changes_of_a_data_interface_are_sent(self, mock_get, mock_patch):
        mock_get.return_value = _realm_iface(address="10.0.0.9")
        module = _module(name="tenant1::vip1", address="10.0.0.10", services="data")
        blade = _blade()
        _run(modify_iface, module, blade)
        module.fail_json.assert_not_called()
        mock_patch.assert_called_once_with(address="10.0.0.10")

    @patch(MODULE_PATH + ".NetworkInterfacePatch")
    @patch(MODULE_PATH + ".get_iface")
    def test_detach_on_another_service_is_left_to_the_array(self, mock_get, mock_patch):
        mock_get.return_value = _realm_iface(services=["replication"])
        module = _module(name="tenant1::vip1", attached_server="")
        blade = _blade()
        _run(modify_iface, module, blade)
        module.fail_json.assert_not_called()
        mock_patch.assert_called_once_with(attached_servers=[])


@patch(MODULE_PATH + ".get_error_message", _message)
@patch(MODULE_PATH + ".LooseVersion", _version)
@patch(MODULE_PATH + ".delete_iface")
@patch(MODULE_PATH + ".modify_iface")
@patch(MODULE_PATH + ".create_iface")
@patch(MODULE_PATH + ".get_iface")
@patch(MODULE_PATH + ".get_rest_api_version")
@patch(MODULE_PATH + ".get_system")
@patch(MODULE_PATH + ".AnsibleModule")
class TestMainRealm:
    """Checks made in main() before an interface is created or modified."""

    def _setup(self, mock_am, mock_gs, mock_ver, mock_get, iface, **params):
        version = params.pop("version", "2.30")
        module = _module(**params)
        blade = _blade()
        blade.get_realms.side_effect = lambda names: _found(*names)
        mock_am.return_value = module
        mock_gs.return_value = blade
        mock_ver.return_value = version
        mock_get.return_value = iface
        return module, blade

    def _main(self):
        try:
            main()
        except SystemExit:
            pass

    @pytest.mark.parametrize("name", ["vip*", "*", "vip1,vip2", "tenant1::*"])
    def test_name_of_more_than_one_interface_is_refused_before_any_request(
        self,
        mock_am,
        mock_gs,
        mock_ver,
        mock_get,
        mock_create,
        mock_modify,
        mock_delete,
        name,
    ):
        """A task that creates or changes names one interface."""
        module, blade = self._setup(
            mock_am, mock_gs, mock_ver, mock_get, _iface(), name=name
        )
        self._main()
        module.fail_json.assert_called_once()
        assert name in module.fail_json.call_args[1]["msg"]
        module.warn.assert_not_called()
        mock_gs.assert_not_called()
        mock_get.assert_not_called()
        mock_create.assert_not_called()
        mock_modify.assert_not_called()
        mock_delete.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("existing", [True, False])
    def test_realm_server_on_an_array_level_interface_is_refused(
        self,
        mock_am,
        mock_gs,
        mock_ver,
        mock_get,
        mock_create,
        mock_modify,
        mock_delete,
        existing,
        check_mode,
    ):
        iface = None
        if existing:
            iface = _iface(attached=None, services=["egress-only"], rdma=False)
        module, blade = self._setup(
            mock_am,
            mock_gs,
            mock_ver,
            mock_get,
            iface,
            services="data",
            attached_server="tenant1::srv1",
        )
        module.check_mode = check_mode
        self._main()
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "vip1" in msg and "tenant1::srv1" in msg
        assert "tenant1::<interface>" in msg
        mock_create.assert_not_called()
        mock_modify.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("existing", [True, False])
    @pytest.mark.parametrize(
        "server", ["tenant2::srv1", "_array_server", "_ARRAY_SERVER"]
    )
    def test_server_outside_the_realm_of_the_interface_is_refused(
        self,
        mock_am,
        mock_gs,
        mock_ver,
        mock_get,
        mock_create,
        mock_modify,
        mock_delete,
        server,
        existing,
        check_mode,
    ):
        """A server of another realm, and the default _array_server, which
        the array always reads as the array-level server."""
        module, blade = self._setup(
            mock_am,
            mock_gs,
            mock_ver,
            mock_get,
            _realm_iface() if existing else None,
            name="tenant1::vip1",
            attached_server=server,
        )
        module.check_mode = check_mode
        self._main()
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert server in msg
        assert "tenant1::<server>" in msg
        blade.get_realms.assert_not_called()
        mock_create.assert_not_called()
        mock_modify.assert_not_called()

    def test_default_server_on_an_array_level_interface_is_accepted(
        self,
        mock_am,
        mock_gs,
        mock_ver,
        mock_get,
        mock_create,
        mock_modify,
        mock_delete,
    ):
        module, blade = self._setup(
            mock_am,
            mock_gs,
            mock_ver,
            mock_get,
            _iface(attached="fred"),
            attached_server="_array_server",
        )
        self._main()
        module.fail_json.assert_not_called()
        mock_modify.assert_called_once()

    @pytest.mark.parametrize(
        "name,server",
        [
            ("tenant1::vip1", "tenant1::srv1"),
            ("tenant1::vip1", "TENANT1::srv1"),
            ("TENANT1::vip1", "tenant1::srv1"),
            ("tenant1::vip1", "srv1"),
            ("tenant1::vip1", ""),
        ],
    )
    def test_server_of_the_realm_of_the_interface_is_accepted(
        self,
        mock_am,
        mock_gs,
        mock_ver,
        mock_get,
        mock_create,
        mock_modify,
        mock_delete,
        name,
        server,
    ):
        module, blade = self._setup(
            mock_am,
            mock_gs,
            mock_ver,
            mock_get,
            _realm_iface(),
            name=name,
            attached_server=server,
        )
        self._main()
        module.fail_json.assert_not_called()
        mock_modify.assert_called_once()

    def test_realm_of_the_name_the_array_holds_decides(
        self,
        mock_am,
        mock_gs,
        mock_ver,
        mock_get,
        mock_create,
        mock_modify,
        mock_delete,
    ):
        """An array-level interface found under a name the task wrote with
        blanks around it stays an array-level interface."""
        module, blade = self._setup(
            mock_am,
            mock_gs,
            mock_ver,
            mock_get,
            _iface(),
            name=" vip1 ",
            attached_server="tenant1::srv1",
        )
        self._main()
        module.fail_json.assert_called_once()
        assert "interface vip1 to" in module.fail_json.call_args[1]["msg"]
        mock_modify.assert_not_called()

    def test_absent_does_not_look_at_the_server(
        self,
        mock_am,
        mock_gs,
        mock_ver,
        mock_get,
        mock_create,
        mock_modify,
        mock_delete,
    ):
        module, blade = self._setup(
            mock_am,
            mock_gs,
            mock_ver,
            mock_get,
            _iface(),
            state="absent",
            attached_server="tenant1::srv1",
        )
        self._main()
        module.fail_json.assert_not_called()
        mock_delete.assert_called_once()

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_create_in_a_realm_that_does_not_exist_fails(
        self,
        mock_am,
        mock_gs,
        mock_ver,
        mock_get,
        mock_create,
        mock_modify,
        mock_delete,
        check_mode,
    ):
        module, blade = self._setup(
            mock_am,
            mock_gs,
            mock_ver,
            mock_get,
            None,
            name="tenant9::vip1",
            services="egress-only",
        )
        module.check_mode = check_mode
        blade.get_realms.side_effect = None
        blade.get_realms.return_value = _error("Realm does not exist.")
        self._main()
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "realm tenant9 does not exist" in msg
        mock_create.assert_not_called()

    def test_create_in_a_realm_that_exists_goes_on(
        self,
        mock_am,
        mock_gs,
        mock_ver,
        mock_get,
        mock_create,
        mock_modify,
        mock_delete,
    ):
        module, blade = self._setup(
            mock_am,
            mock_gs,
            mock_ver,
            mock_get,
            None,
            name="TENANT1::vip1",
            services="egress-only",
        )
        blade.get_realms.side_effect = None
        blade.get_realms.return_value = _found("tenant1")
        self._main()
        module.fail_json.assert_not_called()
        blade.get_realms.assert_called_once_with(names=["TENANT1"])
        mock_create.assert_called_once()

    def test_realm_lookup_the_array_refuses_is_left_to_the_create(
        self,
        mock_am,
        mock_gs,
        mock_ver,
        mock_get,
        mock_create,
        mock_modify,
        mock_delete,
    ):
        module, blade = self._setup(
            mock_am,
            mock_gs,
            mock_ver,
            mock_get,
            None,
            name="tenant1::vip1",
            services="egress-only",
        )
        blade.get_realms.side_effect = None
        blade.get_realms.return_value = _error("Operation not permitted.")
        self._main()
        module.fail_json.assert_not_called()
        mock_create.assert_called_once()

    def test_no_realm_lookup_below_the_rest_version_of_realms(
        self,
        mock_am,
        mock_gs,
        mock_ver,
        mock_get,
        mock_create,
        mock_modify,
        mock_delete,
    ):
        module, blade = self._setup(
            mock_am,
            mock_gs,
            mock_ver,
            mock_get,
            None,
            name="tenant1::vip1",
            version="2.18",
        )
        blade.get_realms.side_effect = None
        blade.get_realms.return_value = _error("Realm does not exist.")
        self._main()
        blade.get_realms.assert_not_called()
        module.fail_json.assert_not_called()
        mock_create.assert_called_once()

    @pytest.mark.parametrize("existing", [True, False])
    def test_no_realm_lookup_for_other_tasks(
        self,
        mock_am,
        mock_gs,
        mock_ver,
        mock_get,
        mock_create,
        mock_modify,
        mock_delete,
        existing,
    ):
        """Only a create in a realm reads the realm."""
        module, blade = self._setup(
            mock_am,
            mock_gs,
            mock_ver,
            mock_get,
            _realm_iface() if existing else None,
            name="tenant1::vip1" if existing else "vip1",
        )
        self._main()
        blade.get_realms.assert_not_called()
        module.fail_json.assert_not_called()
        assert mock_modify.call_count + mock_create.call_count == 1


@patch(MODULE_PATH + ".get_error_message", _message)
@patch(MODULE_PATH + ".LooseVersion", _version)
@patch(MODULE_PATH + ".delete_iface")
@patch(MODULE_PATH + ".modify_iface")
@patch(MODULE_PATH + ".create_iface")
@patch(MODULE_PATH + ".get_rest_api_version")
@patch(MODULE_PATH + ".get_system")
@patch(MODULE_PATH + ".AnsibleModule")
class TestMainRead:
    """A read of the interface that the array refuses, through main()."""

    def _main(self, mock_am, mock_gs, mock_ver, answer, **params):
        module = _module(**params)
        blade = _blade()
        blade.get_network_interfaces.return_value = answer
        mock_am.return_value = module
        mock_gs.return_value = blade
        mock_ver.return_value = "2.30"
        try:
            main()
        except SystemExit:
            pass
        return module

    def test_absent_with_a_refused_read_fails(
        self, mock_am, mock_gs, mock_ver, mock_create, mock_modify, mock_delete
    ):
        module = self._main(
            mock_am,
            mock_gs,
            mock_ver,
            _error("Operation not permitted."),
            state="absent",
        )
        module.fail_json.assert_called_once()
        assert "Operation not permitted." in module.fail_json.call_args[1]["msg"]
        module.exit_json.assert_not_called()
        mock_delete.assert_not_called()

    def test_present_with_a_refused_read_does_not_create(
        self, mock_am, mock_gs, mock_ver, mock_create, mock_modify, mock_delete
    ):
        module = self._main(
            mock_am, mock_gs, mock_ver, _error("Operation not permitted.")
        )
        module.fail_json.assert_called_once()
        mock_create.assert_not_called()

    def test_absent_of_an_interface_that_does_not_exist_is_unchanged(
        self, mock_am, mock_gs, mock_ver, mock_create, mock_modify, mock_delete
    ):
        module = self._main(
            mock_am,
            mock_gs,
            mock_ver,
            _error("Network does not exist."),
            name="tenant1::vip1",
            state="absent",
        )
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        mock_delete.assert_not_called()


@patch(MODULE_PATH + ".get_error_message", _message)
class TestAddressedByTheStoredName:
    """The array finds an interface under a name in another case, but
    refuses to change one whose realm is written in another case, so a
    write names the interface as the array holds it."""

    @pytest.mark.parametrize(
        "given,stored",
        [("TENANT1::vip1", "tenant1::vip1"), ("VIP1", "vip1"), ("vip1", "vip1")],
    )
    @patch(MODULE_PATH + ".NetworkInterfacePatch")
    @patch(MODULE_PATH + ".get_iface")
    def test_modify_names_the_interface_as_the_array_holds_it(
        self, mock_get, mock_patch, given, stored
    ):
        if "::" in stored:
            mock_get.return_value = _realm_iface(name=stored, address="10.0.0.9")
        else:
            mock_get.return_value = _iface(address="10.0.0.9")
        module = _module(name=given, address="10.0.0.10")
        blade = _blade()
        _run(modify_iface, module, blade)
        assert blade.patch_network_interfaces.call_args[1]["names"] == [stored]
        mock_patch.assert_called_once_with(address="10.0.0.10")
        module.exit_json.assert_called_once_with(changed=True)

    def test_delete_names_the_interface_as_the_array_holds_it(self):
        module = _module(name="TENANT1::vip1", state="absent")
        blade = _blade()
        _run(lambda mod, bld: delete_iface(mod, bld, "tenant1::vip1"), module, blade)
        blade.delete_network_interfaces.assert_called_once_with(names=["tenant1::vip1"])
        module.exit_json.assert_called_once_with(changed=True)

    def test_refused_delete_is_reported_under_the_name_of_the_task(self):
        module = _module(name="TENANT1::vip1", state="absent")
        blade = _blade()
        blade.delete_network_interfaces.return_value = _error(
            "Operation not permitted."
        )
        _run(lambda mod, bld: delete_iface(mod, bld, "tenant1::vip1"), module, blade)
        msg = module.fail_json.call_args[1]["msg"]
        assert "TENANT1::vip1" in msg
        assert "Operation not permitted." in msg

    @patch(MODULE_PATH + ".LooseVersion", _version)
    @patch(MODULE_PATH + ".delete_iface")
    @patch(MODULE_PATH + ".get_iface")
    @patch(MODULE_PATH + ".get_rest_api_version")
    @patch(MODULE_PATH + ".get_system")
    @patch(MODULE_PATH + ".AnsibleModule")
    def test_main_hands_the_stored_name_to_the_delete(
        self, mock_am, mock_gs, mock_ver, mock_get, mock_delete
    ):
        module = _module(name="TENANT1::vip1", state="absent")
        blade = _blade()
        mock_am.return_value = module
        mock_gs.return_value = blade
        mock_ver.return_value = "2.30"
        mock_get.return_value = _realm_iface()
        try:
            main()
        except SystemExit:
            pass
        mock_delete.assert_called_once_with(module, blade, "tenant1::vip1")


@patch(MODULE_PATH + ".get_error_message", _message)
@patch(MODULE_PATH + ".NetworkInterfacePatch")
@patch(MODULE_PATH + ".get_iface")
class TestServerOnAnEgressOnlyInterface:
    """The array refuses a server on an egress-only interface
    ("Egress-only network interfaces cannot have a server specified."), so
    a task that leaves services out is judged by the service of the
    interface."""

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_attach_with_services_left_out_is_refused(
        self, mock_get, mock_patch, check_mode
    ):
        mock_get.return_value = _iface(
            attached=None, services=["egress-only"], rdma=False
        )
        module = _module(attached_server="fred")
        module.check_mode = check_mode
        blade = _server_blade("fred")
        _run(modify_iface, module, blade)
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "vip1 is an egress-only interface" in msg
        assert "services to data" in msg
        assert "fred" in msg
        blade.get_servers.assert_not_called()
        blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_attach_in_a_realm_with_services_left_out_is_refused(
        self, mock_get, mock_patch, check_mode
    ):
        """The last step of a realm bring-up without services data."""
        mock_get.return_value = _realm_iface(attached=None, services=["egress-only"])
        module = _module(name="tenant1::vip1", attached_server="srv1")
        module.check_mode = check_mode
        blade = _server_blade("tenant1::srv1")
        _run(modify_iface, module, blade)
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "tenant1::vip1 is an egress-only interface" in msg
        assert "tenant1::srv1" in msg
        blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_not_called()

    def test_other_changes_are_not_sent_with_the_refused_server(
        self, mock_get, mock_patch
    ):
        mock_get.return_value = _iface(
            address="10.0.0.9", attached=None, services=["egress-only"], rdma=False
        )
        module = _module(address="10.0.0.10", attached_server="fred")
        blade = _server_blade("fred")
        _run(modify_iface, module, blade)
        module.fail_json.assert_called_once()
        blade.patch_network_interfaces.assert_not_called()

    @pytest.mark.parametrize("server", [None, ""])
    def test_no_server_on_an_egress_only_interface_is_unchanged(
        self, mock_get, mock_patch, server
    ):
        mock_get.return_value = _iface(
            attached=None, services=["egress-only"], rdma=False
        )
        module = _module(attached_server=server)
        blade = _blade()
        _run(modify_iface, module, blade)
        module.fail_json.assert_not_called()
        blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_switch_to_data_with_the_server_is_sent(self, mock_get, mock_patch):
        """Naming the data service in the same task is the way to attach."""
        mock_get.return_value = _iface(
            attached=None, services=["egress-only"], rdma=False
        )
        module = _module(services="data", attached_server="fred")
        blade = _server_blade("fred")
        _run(modify_iface, module, blade)
        module.fail_json.assert_not_called()
        mock_patch.assert_called_once_with(
            services=["data"], attached_servers=[{"name": "fred"}]
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_named_server_on_an_sts_interface_is_left_to_the_array(
        self, mock_get, mock_patch
    ):
        """With services left out the array accepts a named server on an
        existing sts interface, so the request is sent."""
        mock_get.return_value = _iface(
            attached="_array_server", services=["sts"], rdma=False
        )
        module = _module(attached_server="fred")
        blade = _server_blade("fred")
        _run(modify_iface, module, blade)
        module.fail_json.assert_not_called()
        mock_patch.assert_called_once_with(attached_servers=[{"name": "fred"}])
        module.exit_json.assert_called_once_with(changed=True)


# ---------------------------------------------------------------------------
# An array-level interface without a server that is moved to data or sts
# ---------------------------------------------------------------------------

DEFAULT_SERVER_REF = [{"name": "_array_server"}]


def _modify(module, blade, version="2.30"):
    """Run modify_iface as main() does, with the REST version of the array."""
    try:
        modify_iface(module, blade, version)
    except SystemExit:
        pass


def _bare_iface(services, address="10.0.0.10"):
    """An array-level interface without a server, as the array returns an
    egress-only or a replication interface: attached_servers is an empty
    list and RDMA is off."""
    iface = _iface(address=address, attached=None, rdma=False)
    iface.services = services
    return iface


@patch(MODULE_PATH + ".get_error_message", _message)
@patch(MODULE_PATH + ".LooseVersion", _version)
@patch(MODULE_PATH + ".NetworkInterfacePatch")
@patch(MODULE_PATH + ".get_iface")
class TestSwitchWithoutAServerNamesTheDefaultServer:
    """The array gives a new data or sts interface the default server, but
    a change of services alone leaves an interface that had no server
    without one. The request of an array-level interface therefore names
    _array_server when the task names no server."""

    @pytest.mark.parametrize("server", [None, ""])
    @pytest.mark.parametrize("service", ["data", "sts"])
    def test_egress_only_to_data_or_sts(self, mock_get, mock_patch, service, server):
        mock_get.return_value = _bare_iface(["egress-only"])
        module = _module(services=service, attached_server=server)
        blade = _blade()
        _modify(module, blade)
        module.fail_json.assert_not_called()
        mock_patch.assert_called_once_with(
            services=[service], attached_servers=DEFAULT_SERVER_REF
        )
        blade.patch_network_interfaces.assert_called_once_with(
            names=["vip1"], network_interface=mock_patch.return_value
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_default_server_is_not_looked_up(self, mock_get, mock_patch):
        mock_get.return_value = _bare_iface(["egress-only"])
        module = _module(services="data")
        blade = _server_blade()
        _modify(module, blade)
        blade.get_servers.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("service", ["data", "sts"])
    def test_check_mode_reports_the_change_and_sends_nothing(
        self, mock_get, mock_patch, service
    ):
        mock_get.return_value = _bare_iface(["egress-only"])
        module = _module(services=service)
        module.check_mode = True
        blade = _blade()
        _modify(module, blade)
        module.fail_json.assert_not_called()
        blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("current", [["replication"], [], None])
    def test_every_interface_without_a_server_is_covered(
        self, mock_get, mock_patch, current
    ):
        """A replication interface, and one with no service at all, has no
        server either."""
        mock_get.return_value = _bare_iface(current)
        module = _module(services="data")
        blade = _blade()
        _modify(module, blade)
        mock_patch.assert_called_once_with(
            services=["data"], attached_servers=DEFAULT_SERVER_REF
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_other_changes_go_in_the_same_request(self, mock_get, mock_patch):
        mock_get.return_value = _bare_iface(["egress-only"], address="10.0.0.9")
        module = _module(address="10.0.0.10", services="data", rdma_enabled=True)
        blade = _blade()
        _modify(module, blade)
        assert blade.patch_network_interfaces.call_count == 1
        mock_patch.assert_called_once_with(
            address="10.0.0.10",
            services=["data"],
            rdma_enabled=True,
            attached_servers=DEFAULT_SERVER_REF,
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_server_named_in_the_task_is_the_one_sent(self, mock_get, mock_patch):
        mock_get.return_value = _bare_iface(["egress-only"])
        module = _module(services="data", attached_server="fred")
        blade = _server_blade("fred")
        _modify(module, blade)
        mock_patch.assert_called_once_with(
            services=["data"], attached_servers=[{"name": "fred"}]
        )
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("attached", ["_array_server", "fred"])
    def test_interface_that_has_a_server_keeps_it(self, mock_get, mock_patch, attached):
        mock_get.return_value = _iface(attached=attached, rdma=False)
        module = _module(services="sts")
        blade = _blade()
        _modify(module, blade)
        mock_patch.assert_called_once_with(services=["sts"])
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize(
        "current,service",
        [(["egress-only"], "replication"), (["replication"], "egress-only")],
    )
    def test_service_that_takes_no_default_server_gets_none(
        self, mock_get, mock_patch, current, service
    ):
        mock_get.return_value = _bare_iface(current)
        module = _module(services=service)
        blade = _blade()
        _modify(module, blade)
        mock_patch.assert_called_once_with(services=[service])
        module.exit_json.assert_called_once_with(changed=True)

    def test_task_that_states_no_service_and_no_server_sends_nothing(
        self, mock_get, mock_patch
    ):
        """A task about the address alone leaves the server alone."""
        mock_get.return_value = _bare_iface(["data"])
        module = _module()
        blade = _blade()
        _modify(module, blade)
        blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_rerun_after_the_switch_is_unchanged(self, mock_get, mock_patch):
        mock_get.return_value = _iface(attached="_array_server", rdma=True)
        module = _module(services="data")
        blade = _blade()
        _modify(module, blade)
        blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @pytest.mark.parametrize("version", ["2.15", None])
    def test_array_without_servers_is_sent_the_services_only(
        self, mock_get, mock_patch, version
    ):
        """Below REST 2.16 an interface has no attached_servers field."""
        mock_get.return_value = _bare_iface(["replication"])
        module = _module(services="data")
        blade = _blade()
        _modify(module, blade, version)
        mock_patch.assert_called_once_with(services=["data"])
        module.exit_json.assert_called_once_with(changed=True)

    def test_first_rest_version_with_servers(self, mock_get, mock_patch):
        mock_get.return_value = _bare_iface(["replication"])
        module = _module(services="data")
        blade = _blade()
        _modify(module, blade, "2.16")
        mock_patch.assert_called_once_with(
            services=["data"], attached_servers=DEFAULT_SERVER_REF
        )

    def test_refused_request_is_reported(self, mock_get, mock_patch):
        mock_get.return_value = _bare_iface(["egress-only"])
        module = _module(services="data")
        blade = _blade()
        blade.patch_network_interfaces.return_value = _error("boom")
        _modify(module, blade)
        module.fail_json.assert_called_once_with(
            msg="Failed to modify Interface vip1. Error: boom"
        )
        module.exit_json.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("server", [None, ""])
    def test_interface_in_a_realm_to_data_is_still_refused(
        self, mock_get, mock_patch, server, check_mode
    ):
        """The default server is an array-level server."""
        mock_get.return_value = _realm_iface(
            name="realm1::vip1", attached=None, services=["egress-only"]
        )
        module = _module(name="realm1::vip1", services="data", attached_server=server)
        module.check_mode = check_mode
        blade = _blade()
        _modify(module, blade)
        module.fail_json.assert_called_once()
        assert "a server of realm realm1" in module.fail_json.call_args[1]["msg"]
        blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_not_called()

    def test_interface_in_a_realm_is_sent_the_server_of_its_realm(
        self, mock_get, mock_patch
    ):
        mock_get.return_value = _realm_iface(
            name="realm1::vip1", attached=None, services=["egress-only"]
        )
        module = _module(name="realm1::vip1", services="data", attached_server="srv1")
        blade = _server_blade("realm1::srv1")
        _modify(module, blade)
        mock_patch.assert_called_once_with(
            services=["data"], attached_servers=[{"name": "realm1::srv1"}]
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_interface_in_a_realm_is_never_given_the_default_server(
        self, mock_get, mock_patch
    ):
        """An sts request of an interface in a realm is refused, see
        TestStsInARealm."""
        mock_get.return_value = _realm_iface(
            name="realm1::vip1", attached=None, services=["egress-only"]
        )
        module = _module(name="realm1::vip1", services="sts")
        blade = _blade()
        _modify(module, blade)
        module.fail_json.assert_called_once_with(msg=STS_IN_A_REALM)
        mock_patch.assert_not_called()
        blade.patch_network_interfaces.assert_not_called()


# ---------------------------------------------------------------------------
# A data or sts interface that the array reports without a server
# ---------------------------------------------------------------------------


def _unreported_iface(services, address="10.0.0.10"):
    """An interface of an array that does not report the servers of its
    interfaces: the answer has no attached_servers and no rdma_enabled
    field, although the array has the default server."""
    iface = Mock(spec=["name", "address", "services", "type"])
    iface.name = "vip1"
    iface.address = address
    iface.services = services
    iface.type = "vip"
    return iface


@patch(MODULE_PATH + ".get_error_message", _message)
@patch(MODULE_PATH + ".LooseVersion", _version)
@patch(MODULE_PATH + ".NetworkInterfacePatch")
@patch(MODULE_PATH + ".get_iface")
class TestInterfaceWithoutAServerIsGivenTheDefaultServer:
    """An array-level data or sts interface that the array reports with an
    empty list of servers is handed to _array_server by a task that states
    the service or an empty server. A task that states neither and an
    array that does not report the servers of its interfaces are left
    alone. An interface in a realm is never given the default server: the
    sts service is refused for it, see TestStsInARealm."""

    @pytest.mark.parametrize("server", [None, ""])
    @pytest.mark.parametrize("service", ["data", "sts"])
    def test_task_that_states_the_service_it_has(
        self, mock_get, mock_patch, service, server
    ):
        mock_get.return_value = _bare_iface([service])
        module = _module(services=service, attached_server=server)
        blade = _blade()
        _modify(module, blade)
        module.fail_json.assert_not_called()
        mock_patch.assert_called_once_with(attached_servers=DEFAULT_SERVER_REF)
        blade.patch_network_interfaces.assert_called_once_with(
            names=["vip1"], network_interface=mock_patch.return_value
        )
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("current", ["data", "sts"])
    def test_task_that_states_an_empty_server_only(self, mock_get, mock_patch, current):
        """On data and sts an empty string is the default server."""
        mock_get.return_value = _bare_iface([current])
        module = _module(attached_server="")
        blade = _blade()
        _modify(module, blade)
        module.fail_json.assert_not_called()
        mock_patch.assert_called_once_with(attached_servers=DEFAULT_SERVER_REF)
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize(
        "params",
        [
            {"services": "data"},
            {"services": "data", "attached_server": ""},
            {"attached_server": ""},
        ],
    )
    def test_check_mode_reports_the_change_and_sends_nothing(
        self, mock_get, mock_patch, params
    ):
        mock_get.return_value = _bare_iface(["data"])
        module = _module(**params)
        module.check_mode = True
        blade = _blade()
        _modify(module, blade)
        module.fail_json.assert_not_called()
        blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    def test_default_server_is_not_looked_up(self, mock_get, mock_patch):
        mock_get.return_value = _bare_iface(["data"])
        module = _module(services="data")
        blade = _server_blade()
        _modify(module, blade)
        blade.get_servers.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    def test_other_changes_go_in_the_same_request(self, mock_get, mock_patch):
        mock_get.return_value = _bare_iface(["data"], address="10.0.0.9")
        module = _module(address="10.0.0.10", services="data")
        blade = _blade()
        _modify(module, blade)
        assert blade.patch_network_interfaces.call_count == 1
        mock_patch.assert_called_once_with(
            address="10.0.0.10", attached_servers=DEFAULT_SERVER_REF
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_server_named_in_the_task_is_the_one_sent(self, mock_get, mock_patch):
        mock_get.return_value = _bare_iface(["data"])
        module = _module(services="data", attached_server="fred")
        blade = _server_blade("fred")
        _modify(module, blade)
        mock_patch.assert_called_once_with(attached_servers=[{"name": "fred"}])
        module.exit_json.assert_called_once_with(changed=True)

    def test_address_change_alone_leaves_the_server_alone(self, mock_get, mock_patch):
        mock_get.return_value = _bare_iface(["data"], address="10.0.0.9")
        module = _module(address="10.0.0.10")
        blade = _blade()
        _modify(module, blade)
        mock_patch.assert_called_once_with(address="10.0.0.10")
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize(
        "current,params",
        [
            ("replication", {"services": "replication"}),
            ("replication", {"attached_server": ""}),
            ("egress-only", {"services": "egress-only"}),
            ("egress-only", {"attached_server": ""}),
        ],
    )
    def test_service_that_takes_no_default_server_gets_none(
        self, mock_get, mock_patch, current, params
    ):
        mock_get.return_value = _bare_iface([current])
        module = _module(**params)
        blade = _blade()
        _modify(module, blade)
        module.fail_json.assert_not_called()
        blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @pytest.mark.parametrize("attached", ["_array_server", "fred"])
    @pytest.mark.parametrize("service", ["data", "sts"])
    def test_interface_that_has_a_server_is_unchanged(
        self, mock_get, mock_patch, service, attached
    ):
        mock_get.return_value = _iface(
            attached=attached, services=[service], rdma=False
        )
        module = _module(services=service)
        blade = _blade()
        _modify(module, blade)
        blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @pytest.mark.parametrize("server", [None, ""])
    def test_interface_in_a_realm_is_never_given_the_default_server(
        self, mock_get, mock_patch, server
    ):
        """The default server is an array-level server, so the task is
        refused. A data interface in a realm is covered by
        TestRealmDataInterfaceFoundWithoutAServer and an sts interface by
        TestStsInARealm."""
        mock_get.return_value = _realm_iface(
            name="realm1::vip1", attached=None, services=["sts"]
        )
        module = _module(name="realm1::vip1", services="sts", attached_server=server)
        blade = _blade()
        _modify(module, blade)
        module.fail_json.assert_called_once_with(msg=STS_IN_A_REALM)
        module.warn.assert_not_called()
        blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_not_called()

    @pytest.mark.parametrize(
        "params",
        [
            {"services": "data"},
            {"services": "data", "attached_server": ""},
            {"attached_server": ""},
        ],
    )
    def test_array_that_does_not_report_servers_is_sent_nothing(
        self, mock_get, mock_patch, params
    ):
        """Such an array answers without the field for every interface, so
        the answer does not say that the interface has no server."""
        mock_get.return_value = _unreported_iface(["data"])
        module = _module(**params)
        blade = _blade()
        _modify(module, blade, "2.17")
        module.fail_json.assert_not_called()
        blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @pytest.mark.parametrize(
        "current,service", [("replication", "data"), ("data", "sts")]
    )
    def test_array_that_does_not_report_servers_is_sent_the_services_only(
        self, mock_get, mock_patch, current, service
    ):
        mock_get.return_value = _unreported_iface([current])
        module = _module(services=service)
        blade = _blade()
        _modify(module, blade, "2.17")
        module.fail_json.assert_not_called()
        mock_patch.assert_called_once_with(services=[service])
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("version", ["2.15", None])
    def test_rest_version_without_servers_is_sent_nothing(
        self, mock_get, mock_patch, version
    ):
        mock_get.return_value = _bare_iface(["data"])
        module = _module(services="data")
        blade = _blade()
        _modify(module, blade, version)
        blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_first_rest_version_with_servers(self, mock_get, mock_patch):
        mock_get.return_value = _bare_iface(["data"])
        module = _module(services="data")
        blade = _blade()
        _modify(module, blade, "2.16")
        mock_patch.assert_called_once_with(attached_servers=DEFAULT_SERVER_REF)
        module.exit_json.assert_called_once_with(changed=True)

    def test_refused_request_is_reported(self, mock_get, mock_patch):
        mock_get.return_value = _bare_iface(["data"])
        module = _module(services="data")
        blade = _blade()
        blade.patch_network_interfaces.return_value = _error("boom")
        _modify(module, blade)
        module.fail_json.assert_called_once_with(
            msg="Failed to modify Interface vip1. Error: boom"
        )
        module.exit_json.assert_not_called()


@patch(MODULE_PATH + ".get_error_message", _message)
@patch(MODULE_PATH + ".LooseVersion", _version)
@patch(MODULE_PATH + ".NetworkInterfacePatch")
@patch(MODULE_PATH + ".get_iface")
@patch(MODULE_PATH + ".get_rest_api_version")
@patch(MODULE_PATH + ".get_system")
@patch(MODULE_PATH + ".AnsibleModule")
class TestMainSwitchWithoutAServer:
    """The same switch through main(), which hands the REST version of the
    array to the modify."""

    def _main(self, mocks, iface, version="2.30", check_mode=False, **params):
        mock_am, mock_gs, mock_ver, mock_get = mocks
        module = _module(**params)
        module.check_mode = check_mode
        blade = _blade()
        mock_am.return_value = module
        mock_gs.return_value = blade
        mock_ver.return_value = version
        mock_get.return_value = iface
        try:
            main()
        except SystemExit:
            pass
        return module, blade

    @pytest.mark.parametrize("server", [None, ""])
    @pytest.mark.parametrize("service", ["data", "sts"])
    def test_switch_names_the_default_server(
        self, mock_am, mock_gs, mock_ver, mock_get, mock_patch, service, server
    ):
        module, blade = self._main(
            (mock_am, mock_gs, mock_ver, mock_get),
            _bare_iface(["egress-only"]),
            services=service,
            attached_server=server,
        )
        module.fail_json.assert_not_called()
        mock_patch.assert_called_once_with(
            services=[service], attached_servers=DEFAULT_SERVER_REF
        )
        blade.patch_network_interfaces.assert_called_once_with(
            names=["vip1"], network_interface=mock_patch.return_value
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_check_mode_agrees_and_sends_nothing(
        self, mock_am, mock_gs, mock_ver, mock_get, mock_patch
    ):
        module, blade = self._main(
            (mock_am, mock_gs, mock_ver, mock_get),
            _bare_iface(["egress-only"]),
            check_mode=True,
            services="data",
        )
        blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    def test_second_run_is_unchanged(
        self, mock_am, mock_gs, mock_ver, mock_get, mock_patch
    ):
        module, blade = self._main(
            (mock_am, mock_gs, mock_ver, mock_get),
            _iface(attached="_array_server"),
            services="data",
        )
        blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_array_without_servers_is_sent_the_services_only(
        self, mock_am, mock_gs, mock_ver, mock_get, mock_patch
    ):
        module, blade = self._main(
            (mock_am, mock_gs, mock_ver, mock_get),
            _bare_iface(["replication"]),
            version="2.15",
            services="data",
        )
        module.fail_json.assert_not_called()
        mock_patch.assert_called_once_with(services=["data"])
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_interface_in_a_realm_is_refused_before_any_request(
        self, mock_am, mock_gs, mock_ver, mock_get, mock_patch, check_mode
    ):
        module, blade = self._main(
            (mock_am, mock_gs, mock_ver, mock_get),
            _realm_iface(name="realm1::vip1", attached=None, services=["egress-only"]),
            check_mode=check_mode,
            name="realm1::vip1",
            services="data",
        )
        module.fail_json.assert_called_once()
        assert "a server of realm realm1" in module.fail_json.call_args[1]["msg"]
        blade.patch_network_interfaces.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("params", [{"services": "data"}, {"attached_server": ""}])
    def test_data_interface_without_a_server_is_given_the_default_server(
        self, mock_am, mock_gs, mock_ver, mock_get, mock_patch, params, check_mode
    ):
        module, blade = self._main(
            (mock_am, mock_gs, mock_ver, mock_get),
            _bare_iface(["data"]),
            check_mode=check_mode,
            **params
        )
        module.fail_json.assert_not_called()
        if check_mode:
            blade.patch_network_interfaces.assert_not_called()
        else:
            mock_patch.assert_called_once_with(attached_servers=DEFAULT_SERVER_REF)
            blade.patch_network_interfaces.assert_called_once_with(
                names=["vip1"], network_interface=mock_patch.return_value
            )
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize(
        "params,changed",
        [({"services": "data"}, False), ({"services": "sts"}, True)],
    )
    def test_array_that_does_not_report_servers_is_not_sent_one(
        self, mock_am, mock_gs, mock_ver, mock_get, mock_patch, params, changed
    ):
        module, blade = self._main(
            (mock_am, mock_gs, mock_ver, mock_get),
            _unreported_iface(["data"]),
            version="2.17",
            **params
        )
        module.fail_json.assert_not_called()
        if changed:
            mock_patch.assert_called_once_with(services=["sts"])
        else:
            blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_called_once_with(changed=changed)


# ---------------------------------------------------------------------------
# A data interface in a realm that the array reports without a server
# ---------------------------------------------------------------------------

FOUND_WITHOUT_SERVER = (
    "Interface realm1::vip1 is a data interface without a server, which is "
    "not supported for an interface in a realm: set attached_server to a "
    "server of realm realm1, or services to egress-only for an interface "
    "without a server."
)


def _unserved_realm_iface(services=None, address="10.0.0.10"):
    """A data interface in a realm that the array holds without a server:
    attached_servers is an empty list."""
    return _realm_iface(
        name="realm1::vip1",
        address=address,
        attached=None,
        services=["data"] if services is None else services,
    )


@patch(MODULE_PATH + ".get_error_message", _message)
@patch(MODULE_PATH + ".LooseVersion", _version)
@patch(MODULE_PATH + ".NetworkInterfacePatch")
@patch(MODULE_PATH + ".get_iface")
class TestRealmDataInterfaceFoundWithoutAServer:
    """An interface in a realm has no default server, so the module cannot
    repair a data interface there that has none. A task that states the
    data service or an empty server, or that changes the address or RDMA
    and names no server, is refused, so that no request is sent for an
    interface that stays without a server. A task that has nothing to
    change goes on with a warning, and a task that names a server or
    another service is sent."""

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "params",
        [
            {"services": "data"},
            {"attached_server": ""},
            {"services": "data", "attached_server": ""},
            {"services": "data", "rdma_enabled": True},
        ],
    )
    def test_task_that_states_the_service_or_an_empty_server_is_refused(
        self, mock_get, mock_patch, params, check_mode
    ):
        mock_get.return_value = _unserved_realm_iface()
        module = _module(name="realm1::vip1", **params)
        module.check_mode = check_mode
        blade = _blade()
        _modify(module, blade)
        module.fail_json.assert_called_once_with(msg=FOUND_WITHOUT_SERVER)
        module.warn.assert_not_called()
        blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_other_changes_are_not_sent_with_the_refused_task(
        self, mock_get, mock_patch, check_mode
    ):
        mock_get.return_value = _unserved_realm_iface(address="10.0.0.9")
        module = _module(name="realm1::vip1", address="10.0.0.10", services="data")
        module.check_mode = check_mode
        blade = _blade()
        _modify(module, blade)
        module.fail_json.assert_called_once_with(msg=FOUND_WITHOUT_SERVER)
        blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_not_called()

    def test_message_names_the_interface_as_the_array_holds_it(
        self, mock_get, mock_patch
    ):
        mock_get.return_value = _unserved_realm_iface()
        module = _module(name="REALM1::VIP1", services="data")
        blade = _blade()
        _modify(module, blade)
        module.fail_json.assert_called_once_with(msg=FOUND_WITHOUT_SERVER)

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_task_that_states_neither_gives_a_warning(
        self, mock_get, mock_patch, check_mode
    ):
        mock_get.return_value = _unserved_realm_iface()
        module = _module(name="realm1::vip1")
        module.check_mode = check_mode
        blade = _blade()
        _modify(module, blade)
        module.fail_json.assert_not_called()
        module.warn.assert_called_once_with(FOUND_WITHOUT_SERVER)
        blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "params",
        [
            {"address": "10.0.0.10"},
            {"rdma_enabled": True},
            {"address": "10.0.0.10", "rdma_enabled": True},
        ],
    )
    def test_change_of_address_or_rdma_alone_is_refused(
        self, mock_get, mock_patch, params, check_mode
    ):
        """Nothing is sent for an interface that would stay without a
        server, although the task states neither the service nor a server."""
        mock_get.return_value = _unserved_realm_iface(address="10.0.0.9")
        module = _module(name="realm1::vip1", **dict({"address": "10.0.0.9"}, **params))
        module.check_mode = check_mode
        blade = _blade()
        _modify(module, blade)
        module.fail_json.assert_called_once_with(msg=FOUND_WITHOUT_SERVER)
        module.warn.assert_not_called()
        mock_patch.assert_not_called()
        blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_rdma_stated_as_it_is_gives_a_warning(
        self, mock_get, mock_patch, check_mode
    ):
        """A task that has nothing to send is not refused."""
        mock_get.return_value = _unserved_realm_iface()
        module = _module(name="realm1::vip1", rdma_enabled=False)
        module.check_mode = check_mode
        blade = _blade()
        _modify(module, blade)
        module.fail_json.assert_not_called()
        module.warn.assert_called_once_with(FOUND_WITHOUT_SERVER)
        blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "params, sent",
        [
            (
                {"attached_server": "srv1", "rdma_enabled": True},
                {
                    "address": "10.0.0.10",
                    "rdma_enabled": True,
                    "attached_servers": [{"name": "realm1::srv1"}],
                },
            ),
            (
                {"services": "egress-only"},
                {"address": "10.0.0.10", "services": ["egress-only"]},
            ),
        ],
    )
    def test_change_of_address_goes_out_with_the_repair(
        self, mock_get, mock_patch, params, sent, check_mode
    ):
        """The address and RDMA can be changed in the task that gives the
        interface a server or moves it off the data service."""
        mock_get.return_value = _unserved_realm_iface(address="10.0.0.9")
        module = _module(name="realm1::vip1", address="10.0.0.10", **params)
        module.check_mode = check_mode
        blade = _server_blade("realm1::srv1")
        _modify(module, blade)
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        if check_mode:
            blade.patch_network_interfaces.assert_not_called()
        else:
            mock_patch.assert_called_once_with(**sent)
            blade.patch_network_interfaces.assert_called_once_with(
                names=["realm1::vip1"], network_interface=mock_patch.return_value
            )
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "params, sent",
        [
            ({"address": "10.0.0.10"}, {"address": "10.0.0.10"}),
            ({"rdma_enabled": True}, {"rdma_enabled": True}),
            (
                {"address": "10.0.0.10", "services": "data"},
                {"address": "10.0.0.10"},
            ),
        ],
    )
    def test_interface_that_has_its_server_is_changed_as_before(
        self, mock_get, mock_patch, params, sent, check_mode
    ):
        """The refusal is for an interface without a server only."""
        mock_get.return_value = _realm_iface(
            name="realm1::vip1", address="10.0.0.9", attached="realm1::srv1"
        )
        module = _module(name="realm1::vip1", **dict({"address": "10.0.0.9"}, **params))
        module.check_mode = check_mode
        blade = _server_blade("realm1::srv1")
        _modify(module, blade)
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        if check_mode:
            blade.patch_network_interfaces.assert_not_called()
        else:
            mock_patch.assert_called_once_with(**sent)
            blade.patch_network_interfaces.assert_called_once_with(
                names=["realm1::vip1"], network_interface=mock_patch.return_value
            )
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("params", [{}, {"services": "data"}])
    def test_answer_without_the_servers_field_is_changed_as_before(
        self, mock_get, mock_patch, params
    ):
        """An answer that does not hold the field says nothing about the
        server, so a change of the address is sent."""
        iface = _unreported_iface(["data"], address="10.0.0.9")
        iface.name = "realm1::vip1"
        mock_get.return_value = iface
        module = _module(name="realm1::vip1", address="10.0.0.10", **params)
        blade = _blade()
        _modify(module, blade)
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        mock_patch.assert_called_once_with(address="10.0.0.10")
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "params",
        [
            {"attached_server": "srv1"},
            {"attached_server": "realm1::srv1"},
            {"services": "data", "attached_server": "srv1"},
        ],
    )
    def test_task_that_names_a_server_repairs_it(
        self, mock_get, mock_patch, params, check_mode
    ):
        mock_get.return_value = _unserved_realm_iface()
        module = _module(name="realm1::vip1", **params)
        module.check_mode = check_mode
        blade = _server_blade("realm1::srv1")
        _modify(module, blade)
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        if check_mode:
            blade.patch_network_interfaces.assert_not_called()
        else:
            mock_patch.assert_called_once_with(
                attached_servers=[{"name": "realm1::srv1"}]
            )
        module.exit_json.assert_called_once_with(changed=True)

    def test_server_that_does_not_exist_fails_with_its_own_message(
        self, mock_get, mock_patch
    ):
        mock_get.return_value = _unserved_realm_iface()
        module = _module(name="realm1::vip1", attached_server="srv9")
        blade = _server_blade("realm1::srv1")
        _modify(module, blade)
        module.fail_json.assert_called_once()
        assert "the server does not exist" in module.fail_json.call_args[1]["msg"]
        module.warn.assert_not_called()
        blade.patch_network_interfaces.assert_not_called()

    @pytest.mark.parametrize("server", [None, ""])
    def test_switch_to_egress_only_repairs_it(self, mock_get, mock_patch, server):
        mock_get.return_value = _unserved_realm_iface()
        module = _module(
            name="realm1::vip1", services="egress-only", attached_server=server
        )
        blade = _blade()
        _modify(module, blade)
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        mock_patch.assert_called_once_with(services=["egress-only"])
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "params",
        [
            {},
            {"services": "data"},
            {"attached_server": "srv1"},
            {"services": "data", "attached_server": "realm1::srv1"},
        ],
    )
    def test_interface_that_has_its_server_is_unchanged(
        self, mock_get, mock_patch, params, check_mode
    ):
        mock_get.return_value = _realm_iface(
            name="realm1::vip1", attached="realm1::srv1"
        )
        module = _module(name="realm1::vip1", **params)
        module.check_mode = check_mode
        blade = _server_blade("realm1::srv1")
        _modify(module, blade)
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @pytest.mark.parametrize("current", ["egress-only", "replication"])
    @pytest.mark.parametrize("params", [{}, {"attached_server": ""}])
    def test_other_service_without_a_server_is_left_alone(
        self, mock_get, mock_patch, params, current
    ):
        mock_get.return_value = _unserved_realm_iface(services=[current])
        module = _module(name="realm1::vip1", **params)
        blade = _blade()
        _modify(module, blade)
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @pytest.mark.parametrize("params", [{}, {"services": "data"}])
    def test_answer_without_the_servers_field_says_nothing(
        self, mock_get, mock_patch, params
    ):
        """Only an empty list of servers says that the interface has none."""
        iface = _unreported_iface(["data"])
        iface.name = "realm1::vip1"
        mock_get.return_value = iface
        module = _module(name="realm1::vip1", **params)
        blade = _blade()
        _modify(module, blade)
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_array_level_interface_is_not_warned_about(self, mock_get, mock_patch):
        """A task about the address alone leaves an array-level interface
        and its server alone, and one that states the service hands it to
        the default server."""
        mock_get.return_value = _bare_iface(["data"])
        module = _module()
        blade = _blade()
        _modify(module, blade)
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

        module = _module(services="data")
        _modify(module, blade)
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        mock_patch.assert_called_once_with(attached_servers=DEFAULT_SERVER_REF)
        module.exit_json.assert_called_once_with(changed=True)


@patch(MODULE_PATH + ".get_error_message", _message)
@patch(MODULE_PATH + ".LooseVersion", _version)
@patch(MODULE_PATH + ".NetworkInterfacePatch")
@patch(MODULE_PATH + ".get_iface")
@patch(MODULE_PATH + ".get_rest_api_version")
@patch(MODULE_PATH + ".get_system")
@patch(MODULE_PATH + ".AnsibleModule")
class TestMainRealmDataInterfaceFoundWithoutAServer:
    """The same interface through main()."""

    def _main(self, mocks, iface, check_mode=False, **params):
        mock_am, mock_gs, mock_ver, mock_get = mocks
        module = _module(name="realm1::vip1", **params)
        module.check_mode = check_mode
        blade = _server_blade("realm1::srv1")
        mock_am.return_value = module
        mock_gs.return_value = blade
        mock_ver.return_value = "2.30"
        mock_get.return_value = iface
        try:
            main()
        except SystemExit:
            pass
        return module, blade

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("params", [{"services": "data"}, {"attached_server": ""}])
    def test_stated_service_or_empty_server_is_refused(
        self, mock_am, mock_gs, mock_ver, mock_get, mock_patch, params, check_mode
    ):
        module, blade = self._main(
            (mock_am, mock_gs, mock_ver, mock_get),
            _unserved_realm_iface(),
            check_mode=check_mode,
            **params
        )
        module.fail_json.assert_called_once_with(msg=FOUND_WITHOUT_SERVER)
        blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_task_that_states_neither_gives_a_warning(
        self, mock_am, mock_gs, mock_ver, mock_get, mock_patch, check_mode
    ):
        module, blade = self._main(
            (mock_am, mock_gs, mock_ver, mock_get),
            _unserved_realm_iface(),
            check_mode=check_mode,
        )
        module.fail_json.assert_not_called()
        module.warn.assert_called_once_with(FOUND_WITHOUT_SERVER)
        blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_change_of_address_alone_is_refused(
        self, mock_am, mock_gs, mock_ver, mock_get, mock_patch, check_mode
    ):
        module, blade = self._main(
            (mock_am, mock_gs, mock_ver, mock_get),
            _unserved_realm_iface(address="10.0.0.9"),
            check_mode=check_mode,
            address="10.0.0.10",
        )
        module.fail_json.assert_called_once_with(msg=FOUND_WITHOUT_SERVER)
        module.warn.assert_not_called()
        blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_not_called()

    def test_named_server_is_attached(
        self, mock_am, mock_gs, mock_ver, mock_get, mock_patch
    ):
        module, blade = self._main(
            (mock_am, mock_gs, mock_ver, mock_get),
            _unserved_realm_iface(),
            attached_server="srv1",
        )
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        mock_patch.assert_called_once_with(attached_servers=[{"name": "realm1::srv1"}])
        module.exit_json.assert_called_once_with(changed=True)

    def test_interface_that_has_its_server_is_unchanged(
        self, mock_am, mock_gs, mock_ver, mock_get, mock_patch
    ):
        module, blade = self._main(
            (mock_am, mock_gs, mock_ver, mock_get),
            _realm_iface(name="realm1::vip1", attached="realm1::srv1"),
            services="data",
        )
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)


ABSENT_WARNING = "{0} {1!r} is not the name of one object: {2}. Nothing was removed."
A_LIST_OR_PATTERN = "the array reads a comma as a separator of names and * as a pattern"
NO_OBJECT_NAMES = [
    ("vip1,vip2", "name", "vip1,vip2", A_LIST_OR_PATTERN),
    ("vip1,", "name", "vip1,", A_LIST_OR_PATTERN),
    (",vip1", "name", ",vip1", A_LIST_OR_PATTERN),
    ("vip1,vip1", "name", "vip1,vip1", A_LIST_OR_PATTERN),
    ("vip*", "name", "vip*", A_LIST_OR_PATTERN),
    ("vip2*", "name", "vip2*", A_LIST_OR_PATTERN),
    ("*", "name", "*", A_LIST_OR_PATTERN),
    ("tenant1::*", "name", "tenant1::*", A_LIST_OR_PATTERN),
    ("", "name", "", "it is empty"),
    ("  ", "name", "  ", "it is empty"),
    ("vip1\nvip2", "name", "vip1\nvip2", "it holds a control character"),
    ("tenant1::", "interface of name", "", "it is empty"),
    ("tenant1::  ", "interface of name", "  ", "it is empty"),
    ("::vip1", "realm of name", "", "it is empty"),
    (" ::vip1", "realm of name", " ", "it is empty"),
]


def _array(*held):
    """A blade that holds the given interfaces and reads a name as the array
    does: a comma separates names, * is a pattern, white space around a name
    and its letter case are ignored and the stored name is returned. A name
    that is not held answers "Network does not exist.", a pattern without a
    match "Network was not found." and no name at all "Missing or invalid
    parameter."."""
    blade = _blade()
    stored = dict((name.lower(), name) for name in held)

    def get_network_interfaces(names):
        asked = [part.strip().lower() for part in ",".join(names).split(",")]
        asked = [part for part in asked if part]
        if not asked:
            return _error("Missing or invalid parameter.")
        found = []
        for part in asked:
            if "*" in part:
                pattern = "^" + ".*".join(part.split("*")) + "$"
                matches = [key for key in stored if re.match(pattern, key)]
                if not matches:
                    return _error("Network was not found.")
            elif part in stored:
                matches = [part]
            else:
                return _error("Network does not exist.")
            found.extend(stored[key] for key in matches)
        return _found(*found)

    blade.get_network_interfaces.side_effect = get_network_interfaces
    blade.delete_network_interfaces.return_value = _found()
    return blade


@patch(MODULE_PATH + ".get_error_message", _message)
@patch(MODULE_PATH + ".LooseVersion", _version)
@patch(MODULE_PATH + ".get_rest_api_version")
@patch(MODULE_PATH + ".get_system")
@patch(MODULE_PATH + ".AnsibleModule")
class TestMainAbsent:
    """state=absent reports ok for an interface that is not, or cannot be,
    there, through main() and the delete it calls."""

    HELD = ("vip1", "vip2", "vip20", "tenant1::vip1")

    def _main(self, mocks, check_mode=False, version="2.30", blade=None, **params):
        mock_am, mock_gs, mock_ver = mocks
        module = _module(state="absent", **params)
        module.check_mode = check_mode
        blade = blade or _array(*self.HELD)
        mock_am.return_value = module
        mock_gs.return_value = blade
        mock_ver.return_value = version
        try:
            main()
        except SystemExit:
            pass
        return module, blade

    def test_module_runs_with_the_name_helpers_of_the_collection(
        self, mock_am, mock_gs, mock_ver
    ):
        real_common = sys.modules["plugins.module_utils.common"]
        helper = "absent_unless_one_object_name"
        assert getattr(sys.modules[MODULE_PATH], helper) is getattr(real_common, helper)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name,label,shown,reason", NO_OBJECT_NAMES)
    def test_name_of_no_object_ends_the_removal_unchanged(
        self, mock_am, mock_gs, mock_ver, name, label, shown, reason, check_mode
    ):
        """The array would answer most of these names with interfaces, with
        exactly one for vip2*, vip1, and ,vip1: none is deleted."""
        module, blade = self._main(
            (mock_am, mock_gs, mock_ver), check_mode=check_mode, name=name
        )
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once_with(ABSENT_WARNING.format(label, shown, reason))
        mock_gs.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "name", ["vip9", " vip9 ", "tenant1::vip9", "tenant9::vip1"]
    )
    def test_missing_interface_is_unchanged_without_a_warning(
        self, mock_am, mock_gs, mock_ver, name, check_mode
    ):
        module, blade = self._main(
            (mock_am, mock_gs, mock_ver), check_mode=check_mode, name=name
        )
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        blade.get_network_interfaces.assert_called_once_with(names=[name])
        blade.delete_network_interfaces.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "name,stored",
        [
            ("vip1", "vip1"),
            (" vip1 ", "vip1"),
            ("VIP1", "vip1"),
            ("vip2", "vip2"),
            ("TENANT1::Vip1", "tenant1::vip1"),
            (" tenant1::vip1", "tenant1::vip1"),
        ],
    )
    def test_delete_names_the_one_interface_as_it_is_stored(
        self, mock_am, mock_gs, mock_ver, name, stored, check_mode
    ):
        module, blade = self._main(
            (mock_am, mock_gs, mock_ver), check_mode=check_mode, name=name
        )
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        if check_mode:
            blade.delete_network_interfaces.assert_not_called()
        else:
            blade.delete_network_interfaces.assert_called_once_with(names=[stored])

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "values,version",
        [
            ({"attached_server": "srv1"}, "2.15"),
            ({"services": "sts"}, "2.16"),
            ({"services": "egress-only", "attached_server": "srv1"}, "2.30"),
            ({"services": "replication", "rdma_enabled": True}, "2.30"),
            ({"attached_server": "tenant1::srv1"}, "2.30"),
            ({"address": None}, "2.30"),
            ({"address": "not an address"}, "2.30"),
        ],
    )
    def test_values_a_removal_does_not_use_are_not_judged(
        self, mock_am, mock_gs, mock_ver, values, version, check_mode
    ):
        module, blade = self._main(
            (mock_am, mock_gs, mock_ver),
            check_mode=check_mode,
            version=version,
            name="vip1",
            **values
        )
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        blade.get_servers.assert_not_called()
        if check_mode:
            blade.delete_network_interfaces.assert_not_called()
        else:
            blade.delete_network_interfaces.assert_called_once_with(names=["vip1"])

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_refused_read_still_fails(self, mock_am, mock_gs, mock_ver, check_mode):
        """State unknown: the array did not say that the interface is missing."""
        blade = _blade()
        blade.get_network_interfaces.return_value = _error("Operation not permitted.")
        module, blade = self._main(
            (mock_am, mock_gs, mock_ver), check_mode=check_mode, blade=blade
        )
        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg="Failed to read Interface vip1. Error: Operation not permitted."
        )
        blade.delete_network_interfaces.assert_not_called()

    def test_delete_the_array_refuses_still_fails(self, mock_am, mock_gs, mock_ver):
        blade = _array(*self.HELD)
        blade.delete_network_interfaces.return_value = _error(
            "Operation not permitted."
        )
        module, blade = self._main((mock_am, mock_gs, mock_ver), blade=blade)
        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg="Failed to delete network vip1. Error: Operation not permitted."
        )


# ---------------------------------------------------------------------------
# The sts service for an interface in a realm
# ---------------------------------------------------------------------------


def _sts_refused(name):
    """The refusal of the sts service for the interface in a realm called name."""
    return (
        "Interface {0} would be an sts interface without a server, which is "
        "not supported for an interface in a realm: an sts interface can "
        "only use the default server _array_server, which an interface in a "
        "realm cannot use. Use services egress-only for an interface without "
        "a server.".format(name)
    )


STS_IN_A_REALM = _sts_refused("realm1::vip1")
STS_FOUND_WITHOUT_SERVER = (
    "Interface realm1::vip1 is an sts interface without a server, which is "
    "not supported for an interface in a realm: set services to egress-only "
    "for an interface without a server, or remove the interface with state "
    "absent."
)


def _realm_sts_iface(attached=None, address="10.0.0.10"):
    """An sts interface in a realm, without a server unless one is given."""
    return _realm_iface(
        name="realm1::vip1", address=address, attached=attached, services=["sts"]
    )


@patch(MODULE_PATH + ".get_error_message", _message)
@patch(MODULE_PATH + ".LooseVersion", _version)
@patch(MODULE_PATH + ".NetworkInterfacePatch")
@patch(MODULE_PATH + ".get_iface")
class TestStsInARealm:
    """An sts interface can only use the default server, which an interface
    in a realm cannot use, so the sts service is refused for an interface
    in a realm and nothing is sent that makes or leaves one without a
    server. Another service, a named server and a delete are sent."""

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("server", [None, ""])
    @patch(MODULE_PATH + ".NetworkInterface")
    def test_create_is_refused(self, mock_ni, mock_get, mock_patch, server, check_mode):
        module = _module(name="realm1::vip1", services="sts", attached_server=server)
        module.check_mode = check_mode
        blade = _blade()
        _run(create_iface, module, blade)
        module.fail_json.assert_called_once_with(msg=STS_IN_A_REALM)
        mock_ni.assert_not_called()
        blade.post_network_interfaces.assert_not_called()
        module.exit_json.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("server", [None, ""])
    @pytest.mark.parametrize(
        "current,attached",
        [
            ("egress-only", None),
            ("replication", None),
            ("data", None),
            ("data", "realm1::srv1"),
        ],
    )
    def test_switch_to_sts_is_refused(
        self, mock_get, mock_patch, current, attached, server, check_mode
    ):
        mock_get.return_value = _realm_iface(
            name="realm1::vip1", attached=attached, services=[current]
        )
        module = _module(name="realm1::vip1", services="sts", attached_server=server)
        module.check_mode = check_mode
        blade = _blade()
        _modify(module, blade)
        module.fail_json.assert_called_once_with(msg=STS_IN_A_REALM)
        module.warn.assert_not_called()
        mock_patch.assert_not_called()
        blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("attached", [None, "realm1::srv1"])
    @pytest.mark.parametrize("address", ["10.0.0.10", "10.0.0.11"])
    def test_restated_sts_is_refused(
        self, mock_get, mock_patch, address, attached, check_mode
    ):
        """A task that states the service is refused whether or not it has
        anything to change, as the task alone decides it."""
        mock_get.return_value = _realm_sts_iface(attached=attached)
        module = _module(name="realm1::vip1", services="sts", address=address)
        module.check_mode = check_mode
        blade = _blade()
        _modify(module, blade)
        module.fail_json.assert_called_once_with(msg=STS_IN_A_REALM)
        blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("address", ["10.0.0.10", "10.0.0.11"])
    def test_detach_is_refused(self, mock_get, mock_patch, address, check_mode):
        """With services left out, an empty attached_server would leave the
        sts interface without a server."""
        mock_get.return_value = _realm_sts_iface(attached="realm1::srv1")
        module = _module(name="realm1::vip1", attached_server="", address=address)
        module.check_mode = check_mode
        blade = _blade()
        _modify(module, blade)
        module.fail_json.assert_called_once_with(msg=STS_IN_A_REALM)
        mock_patch.assert_not_called()
        blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "params",
        [
            {"address": "10.0.0.11"},
            {"attached_server": ""},
            {"address": "10.0.0.11", "attached_server": ""},
        ],
    )
    def test_interface_found_without_a_server_is_not_changed_as_it_is(
        self, mock_get, mock_patch, params, check_mode
    ):
        mock_get.return_value = _realm_sts_iface()
        module = _module(name="REALM1::VIP1", **params)
        module.check_mode = check_mode
        blade = _blade()
        _modify(module, blade)
        module.fail_json.assert_called_once_with(msg=STS_FOUND_WITHOUT_SERVER)
        module.warn.assert_not_called()
        mock_patch.assert_not_called()
        blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_change_of_rdma_is_refused_for_an_interface_found_without_a_server(
        self, mock_get, mock_patch, check_mode
    ):
        """A change of RDMA is a request for an interface that stays
        without a server, as a change of the address is."""
        iface = _realm_sts_iface()
        iface.rdma_enabled = True
        mock_get.return_value = iface
        module = _module(name="realm1::vip1", rdma_enabled=False)
        module.check_mode = check_mode
        blade = _blade()
        _modify(module, blade)
        module.fail_json.assert_called_once_with(msg=STS_FOUND_WITHOUT_SERVER)
        module.warn.assert_not_called()
        mock_patch.assert_not_called()
        blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_interface_found_without_a_server_gives_a_warning(
        self, mock_get, mock_patch, check_mode
    ):
        """A task that has nothing to send is not refused."""
        mock_get.return_value = _realm_sts_iface()
        module = _module(name="realm1::vip1")
        module.check_mode = check_mode
        blade = _blade()
        _modify(module, blade)
        module.fail_json.assert_not_called()
        module.warn.assert_called_once_with(STS_FOUND_WITHOUT_SERVER)
        blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "params,sent",
        [
            ({"services": "egress-only"}, {"services": ["egress-only"]}),
            (
                {"services": "egress-only", "address": "10.0.0.11"},
                {"services": ["egress-only"], "address": "10.0.0.11"},
            ),
            ({"services": "replication"}, {"services": ["replication"]}),
            (
                {"services": "data", "attached_server": "srv1"},
                {
                    "services": ["data"],
                    "attached_servers": [{"name": "realm1::srv1"}],
                },
            ),
            (
                {"attached_server": "srv1"},
                {"attached_servers": [{"name": "realm1::srv1"}]},
            ),
        ],
    )
    def test_another_service_or_a_named_server_is_sent_as_before(
        self, mock_get, mock_patch, params, sent, check_mode
    ):
        mock_get.return_value = _realm_sts_iface()
        module = _module(name="realm1::vip1", **params)
        module.check_mode = check_mode
        blade = _server_blade("realm1::srv1")
        _modify(module, blade)
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        if check_mode:
            blade.patch_network_interfaces.assert_not_called()
        else:
            mock_patch.assert_called_once_with(**sent)
            blade.patch_network_interfaces.assert_called_once_with(
                names=["realm1::vip1"], network_interface=mock_patch.return_value
            )
        module.exit_json.assert_called_once_with(changed=True)

    def test_switch_to_data_without_a_server_keeps_its_own_refusal(
        self, mock_get, mock_patch
    ):
        mock_get.return_value = _realm_sts_iface()
        module = _module(name="realm1::vip1", services="data")
        blade = _blade()
        _modify(module, blade)
        module.fail_json.assert_called_once()
        assert (
            "would be a data interface without a server"
            in module.fail_json.call_args[1]["msg"]
        )
        blade.patch_network_interfaces.assert_not_called()

    @pytest.mark.parametrize(
        "params,sent",
        [({}, None), ({"address": "10.0.0.11"}, {"address": "10.0.0.11"})],
    )
    def test_interface_that_has_a_server_is_handled_as_before(
        self, mock_get, mock_patch, params, sent
    ):
        mock_get.return_value = _realm_sts_iface(attached="realm1::srv1")
        module = _module(name="realm1::vip1", **params)
        blade = _blade()
        _modify(module, blade)
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        if sent:
            mock_patch.assert_called_once_with(**sent)
        else:
            blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_called_once_with(changed=bool(sent))

    @pytest.mark.parametrize(
        "params,sent",
        [
            ({}, None),
            ({"attached_server": ""}, None),
            ({"address": "10.0.0.11"}, {"address": "10.0.0.11"}),
        ],
    )
    def test_answer_without_the_servers_field_is_handled_as_before(
        self, mock_get, mock_patch, params, sent
    ):
        """Only an empty list of servers says that the interface has none."""
        iface = _unreported_iface(["sts"])
        iface.name = "realm1::vip1"
        mock_get.return_value = iface
        module = _module(name="realm1::vip1", **params)
        blade = _blade()
        _modify(module, blade)
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        if sent:
            mock_patch.assert_called_once_with(**sent)
        else:
            blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_called_once_with(changed=bool(sent))

    @pytest.mark.parametrize("params", [{}, {"services": "sts"}])
    def test_array_level_sts_interface_is_handled_as_before(
        self, mock_get, mock_patch, params
    ):
        """An array-level sts interface found without a server is given the
        default server when the task states the service, and left alone
        when it does not."""
        mock_get.return_value = _bare_iface(["sts"])
        module = _module(**params)
        blade = _blade()
        _modify(module, blade)
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        if params:
            mock_patch.assert_called_once_with(attached_servers=DEFAULT_SERVER_REF)
        else:
            blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_called_once_with(changed=bool(params))

    @patch(MODULE_PATH + ".NetworkInterface")
    def test_array_level_create_is_sent_as_before(self, mock_ni, mock_get, mock_patch):
        module = _module(services="sts")
        blade = _blade()
        _run(create_iface, module, blade)
        module.fail_json.assert_not_called()
        mock_ni.assert_called_once_with(
            address="10.0.0.10", services=["sts"], type="vip"
        )
        blade.post_network_interfaces.assert_called_once()
        module.exit_json.assert_called_once_with(changed=True)


@patch(MODULE_PATH + ".get_error_message", _message)
@patch(MODULE_PATH + ".LooseVersion", _version)
@patch(MODULE_PATH + ".NetworkInterfacePatch")
@patch(MODULE_PATH + ".get_iface")
@patch(MODULE_PATH + ".get_rest_api_version")
@patch(MODULE_PATH + ".get_system")
@patch(MODULE_PATH + ".AnsibleModule")
class TestMainStsInARealm:
    """Through main(): the name and the service of the task decide the
    refusal, before the array is contacted."""

    def _main(self, mocks, iface, check_mode=False, **params):
        mock_am, mock_gs, mock_ver, mock_get = mocks
        module = _module(**params)
        module.check_mode = check_mode
        blade = _server_blade("realm1::srv1")
        mock_am.return_value = module
        mock_gs.return_value = blade
        mock_ver.return_value = "2.30"
        mock_get.return_value = iface
        try:
            main()
        except SystemExit:
            pass
        return module, blade

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "server", [None, "", "_array_server", "srv1", "realm1::srv1"]
    )
    @pytest.mark.parametrize(
        "name", ["realm1::vip1", "REALM1::VIP1", " realm1::vip1 ", "Realm1::Vip1"]
    )
    @pytest.mark.parametrize(
        "iface",
        [
            None,
            _realm_iface(name="realm1::vip1", attached=None, services=["egress-only"]),
            _realm_iface(name="realm1::vip1", attached=None, services=["data"]),
            _realm_iface(name="realm1::vip1", attached="realm1::srv1"),
            _realm_iface(name="realm1::vip1", attached=None, services=["sts"]),
        ],
        ids=["missing", "egress-only", "data-no-server", "data", "sts"],
    )
    def test_sts_is_refused_before_the_array_is_contacted(
        self,
        mock_am,
        mock_gs,
        mock_ver,
        mock_get,
        mock_patch,
        iface,
        name,
        server,
        check_mode,
    ):
        """Create, every switch and the restated service, under the name as
        the task gives it."""
        module, blade = self._main(
            (mock_am, mock_gs, mock_ver, mock_get),
            iface,
            check_mode=check_mode,
            name=name,
            services="sts",
            attached_server=server,
        )
        module.fail_json.assert_called_once_with(msg=_sts_refused(name))
        mock_gs.assert_not_called()
        mock_get.assert_not_called()
        mock_ver.assert_not_called()
        assert blade.method_calls == []
        module.warn.assert_not_called()
        module.exit_json.assert_not_called()

    def test_name_that_is_not_one_interface_keeps_its_own_refusal(
        self, mock_am, mock_gs, mock_ver, mock_get, mock_patch
    ):
        module, blade = self._main(
            (mock_am, mock_gs, mock_ver, mock_get),
            None,
            name="realm1::vip*",
            services="sts",
        )
        module.fail_json.assert_called_once()
        assert (
            "name must be the name of one network interface"
            in module.fail_json.call_args[1]["msg"]
        )
        mock_gs.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("attached", [None, "realm1::srv1"])
    def test_delete_is_sent_whatever_the_task_says_about_the_service(
        self, mock_am, mock_gs, mock_ver, mock_get, mock_patch, attached, check_mode
    ):
        """Removing the interface is the repair."""
        module, blade = self._main(
            (mock_am, mock_gs, mock_ver, mock_get),
            _realm_sts_iface(attached=attached),
            check_mode=check_mode,
            name="REALM1::VIP1",
            state="absent",
            services="sts",
        )
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        if check_mode:
            blade.delete_network_interfaces.assert_not_called()
        else:
            blade.delete_network_interfaces.assert_called_once_with(
                names=["realm1::vip1"]
            )
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_interface_found_without_a_server_gives_a_warning(
        self, mock_am, mock_gs, mock_ver, mock_get, mock_patch, check_mode
    ):
        module, blade = self._main(
            (mock_am, mock_gs, mock_ver, mock_get),
            _realm_sts_iface(),
            check_mode=check_mode,
            name="realm1::vip1",
        )
        module.fail_json.assert_not_called()
        module.warn.assert_called_once_with(STS_FOUND_WITHOUT_SERVER)
        blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "iface,params",
        [
            (_realm_sts_iface(), {"address": "10.0.0.11"}),
            (_realm_sts_iface(), {"attached_server": ""}),
        ],
        ids=["address", "empty-server"],
    )
    def test_interface_found_without_a_server_is_not_changed_as_it_is(
        self,
        mock_am,
        mock_gs,
        mock_ver,
        mock_get,
        mock_patch,
        iface,
        params,
        check_mode,
    ):
        module, blade = self._main(
            (mock_am, mock_gs, mock_ver, mock_get),
            iface,
            check_mode=check_mode,
            name="realm1::vip1",
            **params
        )
        module.fail_json.assert_called_once_with(msg=STS_FOUND_WITHOUT_SERVER)
        blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_detach_is_refused(
        self, mock_am, mock_gs, mock_ver, mock_get, mock_patch, check_mode
    ):
        module, blade = self._main(
            (mock_am, mock_gs, mock_ver, mock_get),
            _realm_sts_iface(attached="realm1::srv1"),
            check_mode=check_mode,
            name="realm1::vip1",
            attached_server="",
        )
        module.fail_json.assert_called_once_with(msg=STS_IN_A_REALM)
        blade.patch_network_interfaces.assert_not_called()
        module.exit_json.assert_not_called()

    def test_switch_to_egress_only_is_sent(
        self, mock_am, mock_gs, mock_ver, mock_get, mock_patch
    ):
        module, blade = self._main(
            (mock_am, mock_gs, mock_ver, mock_get),
            _realm_sts_iface(),
            name="realm1::vip1",
            services="egress-only",
        )
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        mock_patch.assert_called_once_with(services=["egress-only"])
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("name", ["vip1", "VIP1", " vip1 "])
    def test_array_level_interface_is_not_refused(
        self, mock_am, mock_gs, mock_ver, mock_get, mock_patch, name
    ):
        """An array-level egress-only interface is switched to sts with the
        default server, as before."""
        module, blade = self._main(
            (mock_am, mock_gs, mock_ver, mock_get),
            _bare_iface(["egress-only"]),
            name=name,
            services="sts",
        )
        module.fail_json.assert_not_called()
        mock_gs.assert_called_once()
        mock_patch.assert_called_once_with(
            services=["sts"], attached_servers=DEFAULT_SERVER_REF
        )
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("services", [None, "data", "egress-only", "replication"])
    def test_other_services_in_a_realm_reach_the_array(
        self, mock_am, mock_gs, mock_ver, mock_get, mock_patch, services
    ):
        module, blade = self._main(
            (mock_am, mock_gs, mock_ver, mock_get),
            _realm_iface(name="realm1::vip1", attached="realm1::srv1"),
            check_mode=True,
            name="realm1::vip1",
            services=services,
        )
        mock_gs.assert_called_once()
        assert STS_IN_A_REALM not in str(module.fail_json.call_args)
