# Copyright: (c) 2026, Everpure Ansible Team <pure-ansible-team@everpuredata.com>
# GNU General Public License v3.0+ (see COPYING.GPLv3 or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Unit tests for purefb_virtualhost module."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import importlib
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

from plugins.module_utils.version import LooseVersion as RealLooseVersion
from plugins.modules.purefb_virtualhost import (
    main,
    _context_kwargs,
    _find_host,
    _get_host,
)

MOD = "plugins.modules.purefb_virtualhost"
RESERVED = "s3.amazonaws.com"
DEFAULT_SERVER = "_array_server"
KNOWN_SERVERS = (
    DEFAULT_SERVER,
    "tenant_a",
    "tenant_b",
    "tenant_c",
    "tenant1::s3srv",
    "tenant1::s3srv2",
)
# The name of the array that receives the requests
ARRAY = "array1"
# What the array answers when it has no virtual host of that name
NOT_FOUND = "Virtual host does not exist."
# What it answers when it has no server of that name
NO_SERVER = "Server does not exist."
# What it answers to a write addressed in another letter case than it stores
WRONG_CASE = "Object changed during processing. Please try again."
# What it answers when a pattern matches no virtual host, and to a blank name
NO_MATCH = "Virtual host was not found."
BLANK_NAME = "Missing or invalid parameter."
# What it answers to a new name whose realm is not the realm of the host as
# stored, a bare new name for a host in a realm included
OTHER_REALM = "Realm can't be changed with rename."


def _base_params(**overrides):
    params = {
        "name": "acme-s3",
        "state": "present",
        "hostname": None,
        "servers": None,
        "rename": None,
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


def _ref(name):
    """Stand-in for pypureclient Reference so bodies are comparable."""
    return {"name": name}


def _server_refs(servers):
    refs = []
    for srv in servers:
        ref = Mock()
        ref.name = srv
        refs.append(ref)
    return refs


def _vhost(name, hostname=None, servers=(DEFAULT_SERVER,)):
    """A virtual host as the array returns it, attached to servers."""
    vhost = Mock()
    vhost.name = name
    vhost.hostname = hostname if hostname is not None else name
    vhost.attached_servers = _server_refs(servers)
    return vhost


def _response(status_code=200, items=None, total=None, error="array error"):
    res = Mock()
    res.status_code = status_code
    res.items = items if items is not None else []
    if total is not None:
        res.total_item_count = total
    res.error_text = error
    # the errors of an answer, as the SDK lists them
    failure = Mock()
    failure.message = error
    res.errors = [] if status_code == 200 else [failure]
    return res


@pytest.fixture(autouse=True)
def fleet_message_of_the_collection():
    """Give the module the function that words a context outside the fleet.

    The module imports it from module_utils, which this file replaces with a
    stand-in. The function itself needs no client.
    """
    common = importlib.import_module("plugins.module_utils.common")
    with patch(MOD + ".context_not_in_fleet", common.context_not_in_fleet, create=True):
        yield


def _error_of(res):
    """Stand-in for get_error_message: the message the response carries."""
    return res.error_text


def _realm_defaults(server):
    """A realms/defaults item; server None means no default is set."""
    defaults = Mock()
    defaults.object_store = []
    if server is not None:
        entry = Mock()
        entry.server.name = server
        defaults.object_store = [entry]
    return defaults


def _blade(existing=None, servers=KNOWN_SERVERS, realm_defaults=None):
    """A small stateful stand-in for the array.

    existing maps vhost name -> vhost object; unknown names return 400 with
    the array's "does not exist" message (the array's behaviour for a names=
    filter on a missing object). A GET matches names without regard to case
    and to white space around them, reads * as a pattern and a comma as a
    separator of names, and answers with every host that matches, while a
    PATCH or DELETE is refused unless the host is addressed by its name as
    stored, all as on the array. A PATCH with a new name is refused as well
    unless that name carries the realm of the host as stored: a bare new
    name does not rename a host in a realm. A GET with no names lists every
    host. POST, PATCH and DELETE change that state so that a later GET reads
    it back.
    servers are the server names GET /servers knows: that look-up ignores
    case and white space and splits on commas as well, has no patterns, and
    answers with the stored names. realm_defaults maps a realm name to its
    default object store server (None for a realm without one); a realm is
    found whatever the letter case of its name.

    blade.quirks makes the array misbehave for the defence-in-depth tests:
    post_without_servers, hidden (names a GET cannot read), ignore_attach,
    detach_drops_all, fail_patch (callable on the PATCH body), post_fails
    (the POST answers 400 and leaves "nothing", a host "left_empty" or a
    host "left_attached" behind).
    """
    hosts = dict(existing or {})
    realm_defaults = realm_defaults or {}
    blade = Mock()
    blade.hosts = hosts
    blade.quirks = {}
    blade.get_fleets.return_value = _response(200, items=[])
    # the array is called array1 and is in no fleet
    array = Mock()
    array.name = ARRAY
    blade.get_arrays.return_value = _response(200, items=[array])

    def _key(name):
        """The stored spelling of a host name, or the name when it is new."""
        for stored in hosts:
            if stored.lower() == name.lower():
                return stored
        return name

    def _get(**kwargs):
        names = kwargs.get("names")
        if names is None:
            return _response(200, items=list(hosts.values()), total=len(hosts))
        if names[0] in blade.quirks.get("hidden", ()):
            return _response(400, items=[], error=NOT_FOUND)
        if not names[0].strip():
            return _response(400, items=[], error=BLANK_NAME)
        found = []
        for part in names[0].split(","):
            pattern = ".*".join(
                re.escape(piece) for piece in part.strip().lower().split("*")
            )
            hits = [stored for stored in hosts if re.fullmatch(pattern, stored.lower())]
            if not hits:
                error = NO_MATCH if "*" in part else NOT_FOUND
                return _response(400, items=[], error=error)
            found += [stored for stored in hits if stored not in found]
        return _response(200, items=[hosts[stored] for stored in found])

    def _post(**kwargs):
        name = kwargs["names"][0]
        body = kwargs.get("object_store_virtual_host") or {}
        attached = [ref["name"] for ref in body.get("attached_servers", [])]
        failure = blade.quirks.get("post_fails")
        if failure == "nothing":
            return _response(400)
        if blade.quirks.get("post_without_servers") or failure == "left_empty":
            attached = []
        hosts[name] = _vhost(name, hostname=body.get("hostname"), servers=attached)
        return _response(400 if failure else 200)

    def _patch(**kwargs):
        name = kwargs["names"][0]
        body = kwargs["object_store_virtual_host"]
        fail_patch = blade.quirks.get("fail_patch")
        if fail_patch is not None and fail_patch(body):
            return _response(400)
        if name not in hosts and _key(name) in hosts:
            return _response(400, error=WRONG_CASE)
        if "name" in body and (
            body["name"].rpartition("::")[0] != name.rpartition("::")[0]
        ):
            return _response(400, error=OTHER_REALM)
        vhost = hosts[name]
        attached = [ref.name for ref in vhost.attached_servers]
        if not blade.quirks.get("ignore_attach"):
            attached += [ref["name"] for ref in body.get("add_attached_servers", [])]
        detach = [ref["name"] for ref in body.get("remove_attached_servers", [])]
        attached = [srv for srv in attached if srv not in detach]
        if detach and blade.quirks.get("detach_drops_all"):
            attached = []
        vhost.attached_servers = _server_refs(attached)
        if "hostname" in body:
            vhost.hostname = body["hostname"]
        if "name" in body:
            vhost.name = body["name"]
            hosts[body["name"]] = hosts.pop(name)
        return _response(200)

    def _delete(**kwargs):
        name = kwargs["names"][0]
        if name not in hosts and _key(name) in hosts:
            return _response(400, error=WRONG_CASE)
        hosts.pop(name, None)
        return _response(200)

    def _get_servers(**kwargs):
        known = dict((srv.lower(), srv) for srv in servers)
        found = []
        for name in kwargs.get("names") or []:
            for part in name.split(","):
                stored = known.get(part.strip().lower())
                if stored is None:
                    return _response(400, items=[], error=NO_SERVER)
                if stored not in found:
                    found.append(stored)
        return _response(200, items=_server_refs(found))

    def _get_realms_defaults(**kwargs):
        # The array finds a realm whatever the letter case of its name.
        known = dict((realm.lower(), realm) for realm in realm_defaults)
        realm = known.get(kwargs["realm_names"][0].lower())
        if realm is None:
            return _response(400, items=[])
        return _response(200, items=[_realm_defaults(realm_defaults[realm])])

    blade.get_object_store_virtual_hosts.side_effect = _get
    blade.post_object_store_virtual_hosts.side_effect = _post
    blade.patch_object_store_virtual_hosts.side_effect = _patch
    blade.delete_object_store_virtual_hosts.side_effect = _delete
    blade.get_servers.side_effect = _get_servers
    blade.get_realms_defaults.side_effect = _get_realms_defaults
    return blade


def _run(module, blade, api_version="2.30"):
    """Run main() with the module/blade mocks and the given REST version.

    module.logins is the number of times the array was logged in to.
    """
    with patch(MOD + ".AnsibleModule", return_value=module), patch(
        MOD + ".get_system", return_value=blade
    ) as get_system, patch(
        MOD + ".get_rest_api_version", return_value=api_version
    ), patch(
        MOD + ".LooseVersion", RealLooseVersion
    ), patch(
        MOD + ".HAS_PYPURECLIENT", True
    ), patch(
        MOD + ".Reference", side_effect=_ref
    ), patch(
        MOD + ".ObjectStoreVirtualHost", side_effect=lambda **kw: kw
    ), patch(
        MOD + ".ObjectStoreVirtualHostPatch", side_effect=lambda **kw: kw
    ), patch(
        MOD + ".get_error_message", side_effect=_error_of
    ):
        try:
            main()
        except SystemExit:
            pass
        module.logins = get_system.call_count


def _changed(module):
    module.exit_json.assert_called_once()
    return module.exit_json.call_args[1]["changed"]


def _failure(module):
    """The message of the one and only fail_json; nothing may exit after it."""
    module.fail_json.assert_called_once()
    module.exit_json.assert_not_called()
    return module.fail_json.call_args[1]["msg"]


def _bodies(blade):
    """The bodies of the PATCH requests in the order they were sent."""
    return [
        call[1]["object_store_virtual_host"]
        for call in blade.patch_object_store_virtual_hosts.call_args_list
    ]


def _attached(blade, name):
    return sorted(ref.name for ref in blade.hosts[name].attached_servers)


def _no_writes(blade):
    blade.post_object_store_virtual_hosts.assert_not_called()
    blade.patch_object_store_virtual_hosts.assert_not_called()
    blade.delete_object_store_virtual_hosts.assert_not_called()


class TestPurefbVirtualhost:
    """Test cases for purefb_virtualhost module"""

    # ---------------- helper-function unit tests ----------------

    @patch(MOD + ".LooseVersion", RealLooseVersion)
    def test_context_kwargs_empty_without_context(self):
        module = Mock()
        module.params = {"context": ""}
        assert _context_kwargs(module, "2.30") == {}

    @patch(MOD + ".LooseVersion", RealLooseVersion)
    def test_context_kwargs_set_on_supported_version(self):
        module = Mock()
        module.params = {"context": "peer1"}
        assert _context_kwargs(module, "2.17") == {"context_names": ["peer1"]}

    @patch(MOD + ".LooseVersion", RealLooseVersion)
    def test_context_kwargs_ignored_below_fleet_version(self):
        module = Mock()
        module.params = {"context": "peer1"}
        assert _context_kwargs(module, "2.16") == {}

    def test_get_host_returns_item(self):
        vhost = _vhost("acme-s3")
        blade = Mock()
        blade.get_object_store_virtual_hosts.return_value = _response(200, [vhost])
        assert _get_host(blade, "acme-s3", {}) is vhost
        blade.get_object_store_virtual_hosts.assert_called_once_with(names=["acme-s3"])

    def test_get_host_returns_none_on_error(self):
        blade = Mock()
        blade.get_object_store_virtual_hosts.return_value = _response(400, [])
        assert _get_host(blade, "acme-s3", {}) is None

    def test_get_host_passes_context(self):
        blade = Mock()
        blade.get_object_store_virtual_hosts.return_value = _response(200, [])
        assert _get_host(blade, "acme-s3", {"context_names": ["peer1"]}) is None
        blade.get_object_store_virtual_hosts.assert_called_once_with(
            names=["acme-s3"], context_names=["peer1"]
        )

    # ---------------- create ----------------

    def test_create_bare_name_names_the_default_server(self):
        """No servers: the module names the default server in the POST itself"""
        module = _module()
        blade = _blade()
        _run(module, blade)
        blade.get_servers.assert_called_once_with(names=[DEFAULT_SERVER])
        blade.post_object_store_virtual_hosts.assert_called_once_with(
            names=["acme-s3"],
            object_store_virtual_host={"attached_servers": [_ref(DEFAULT_SERVER)]},
        )
        assert _changed(module) is True

    def test_create_bare_name_on_old_api(self):
        """REST 2.16 (no fleet context): the legacy POST by name still works"""
        module = _module()
        blade = _blade()
        _run(module, blade, api_version="2.16")
        blade.get_fleets.assert_not_called()
        blade.post_object_store_virtual_hosts.assert_called_once_with(names=["acme-s3"])
        assert _changed(module) is True

    def test_create_with_hostname_and_servers(self):
        module = _module(hostname="s3.acme.com", servers=["tenant_a", "tenant_b"])
        blade = _blade()
        _run(module, blade)
        blade.post_object_store_virtual_hosts.assert_called_once_with(
            names=["acme-s3"],
            object_store_virtual_host={
                "hostname": "s3.acme.com",
                "attached_servers": [_ref("tenant_a"), _ref("tenant_b")],
            },
        )
        assert _changed(module) is True

    def test_create_with_hostname_only(self):
        """servers omitted: the default server is named next to the hostname"""
        module = _module(hostname="s3.acme.com")
        blade = _blade()
        _run(module, blade)
        blade.post_object_store_virtual_hosts.assert_called_once_with(
            names=["acme-s3"],
            object_store_virtual_host={
                "hostname": "s3.acme.com",
                "attached_servers": [_ref(DEFAULT_SERVER)],
            },
        )
        assert _changed(module) is True

    def test_create_with_context(self):
        module = _module(hostname="s3.acme.com", context="peer1")
        blade = _blade()
        _run(module, blade)
        blade.get_object_store_virtual_hosts.assert_any_call(
            names=["acme-s3"], context_names=["peer1"]
        )
        blade.get_servers.assert_called_once_with(
            names=[DEFAULT_SERVER], context_names=["peer1"]
        )
        blade.post_object_store_virtual_hosts.assert_called_once_with(
            names=["acme-s3"],
            object_store_virtual_host={
                "hostname": "s3.acme.com",
                "attached_servers": [_ref(DEFAULT_SERVER)],
            },
            context_names=["peer1"],
        )

    def test_create_defaults_context_when_in_fleet(self):
        module = _module()
        blade = _blade()
        blade.get_fleets.return_value = _response(200, items=[Mock()])
        local = Mock()
        local.name = "local-array"
        blade.get_arrays.return_value = _response(200, items=[local])
        _run(module, blade)
        blade.post_object_store_virtual_hosts.assert_called_once_with(
            names=["acme-s3"],
            object_store_virtual_host={"attached_servers": [_ref(DEFAULT_SERVER)]},
            context_names=["local-array"],
        )

    def test_create_check_mode_skips_post(self):
        module = _module(check_mode=True, hostname="s3.acme.com")
        blade = _blade()
        _run(module, blade)
        blade.post_object_store_virtual_hosts.assert_not_called()
        assert _changed(module) is True

    def test_create_is_sent_whatever_the_number_of_hosts(self):
        """The array decides how many virtual hosts it holds, not the module"""
        existing = dict(
            ("host-{0}".format(num), _vhost("host-{0}".format(num)))
            for num in range(10)
        )
        module = _module()
        blade = _blade(existing)
        _run(module, blade)
        blade.post_object_store_virtual_hosts.assert_called_once_with(
            names=["acme-s3"],
            object_store_virtual_host={"attached_servers": [_ref(DEFAULT_SERVER)]},
        )
        # the hosts are never listed to be counted
        assert all(
            call[1].get("names") == ["acme-s3"]
            for call in blade.get_object_store_virtual_hosts.call_args_list
        )
        assert _changed(module) is True
        assert len(blade.hosts) == 11

    def test_create_check_mode_with_many_hosts_reports_changed(self):
        existing = dict(
            ("host-{0}".format(num), _vhost("host-{0}".format(num)))
            for num in range(10)
        )
        module = _module(check_mode=True)
        blade = _blade(existing)
        _run(module, blade)
        _no_writes(blade)
        assert _changed(module) is True

    def test_create_refused_by_the_array_reports_its_message(self):
        module = _module()
        blade = _blade()
        blade.post_object_store_virtual_hosts.side_effect = None
        blade.post_object_store_virtual_hosts.return_value = _response(
            400, error="Limit of virtual hosts reached."
        )
        _run(module, blade)
        assert _failure(module) == (
            "Failed to add Object Store Virtual Host acme-s3. "
            "Error: Limit of virtual hosts reached."
        )

    def test_create_api_error_fails(self):
        module = _module(hostname="s3.acme.com")
        blade = _blade()
        blade.post_object_store_virtual_hosts.side_effect = None
        blade.post_object_store_virtual_hosts.return_value = _response(400)
        _run(module, blade)
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "Failed to add" in msg and "array error" in msg

    # ---------------- version gate ----------------

    def test_hostname_below_2_20_fails(self):
        module = _module(hostname="s3.acme.com")
        blade = _blade()
        _run(module, blade, api_version="2.19")
        module.fail_json.assert_called_once()
        assert "2.20" in module.fail_json.call_args[1]["msg"]
        blade.get_object_store_virtual_hosts.assert_not_called()

    def test_servers_below_2_20_fails(self):
        module = _module(servers=["tenant_a"])
        blade = _blade()
        _run(module, blade, api_version="2.19")
        module.fail_json.assert_called_once()
        assert "2.20" in module.fail_json.call_args[1]["msg"]

    def test_rename_below_2_20_fails(self):
        module = _module(rename="acme-object")
        blade = _blade()
        _run(module, blade, api_version="2.19")
        module.fail_json.assert_called_once()
        assert "2.20" in module.fail_json.call_args[1]["msg"]

    def test_sdk_missing_fails(self):
        module = _module()
        with patch(MOD + ".AnsibleModule", return_value=module), patch(
            MOD + ".HAS_PYPURECLIENT", False
        ), patch(MOD + ".get_system") as mock_get_system:
            try:
                main()
            except SystemExit:
                pass
        module.fail_json.assert_called_once()
        assert "py-pure-client" in module.fail_json.call_args[1]["msg"]
        mock_get_system.assert_not_called()

    # ---------------- update: hostname ----------------

    def test_update_hostname_changed(self):
        module = _module(hostname="s3.acme.com")
        blade = _blade({"acme-s3": _vhost("acme-s3", hostname="acme-s3")})
        _run(module, blade)
        blade.patch_object_store_virtual_hosts.assert_called_once_with(
            names=["acme-s3"], object_store_virtual_host={"hostname": "s3.acme.com"}
        )
        assert _changed(module) is True

    def test_update_hostname_unchanged_is_noop(self):
        module = _module(hostname="s3.acme.com")
        blade = _blade({"acme-s3": _vhost("acme-s3", hostname="s3.acme.com")})
        _run(module, blade)
        blade.patch_object_store_virtual_hosts.assert_not_called()
        blade.post_object_store_virtual_hosts.assert_not_called()
        assert _changed(module) is False

    def test_update_hostname_falls_back_to_name_pre_2_20_shape(self):
        """An object without a hostname attribute compares against its name"""
        vhost = Mock(spec=["name", "attached_servers"])
        vhost.name = "acme-s3"
        vhost.attached_servers = _server_refs([DEFAULT_SERVER])
        module = _module(hostname="acme-s3")
        blade = _blade({"acme-s3": vhost})
        _run(module, blade)
        blade.patch_object_store_virtual_hosts.assert_not_called()
        assert _changed(module) is False

    def test_update_hostname_check_mode(self):
        module = _module(check_mode=True, hostname="s3.acme.com")
        blade = _blade({"acme-s3": _vhost("acme-s3")})
        _run(module, blade)
        blade.patch_object_store_virtual_hosts.assert_not_called()
        assert _changed(module) is True

    def test_update_hostname_api_error_fails(self):
        module = _module(hostname="s3.acme.com")
        blade = _blade({"acme-s3": _vhost("acme-s3")})
        blade.quirks["fail_patch"] = lambda body: True
        _run(module, blade)
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "set hostname" in msg and "array error" in msg

    # ---------------- update: servers ----------------

    def test_update_servers_add_only(self):
        module = _module(servers=["_array_server", "tenant_a"])
        blade = _blade({"acme-s3": _vhost("acme-s3", servers=["_array_server"])})
        _run(module, blade)
        blade.patch_object_store_virtual_hosts.assert_called_once_with(
            names=["acme-s3"],
            object_store_virtual_host={"add_attached_servers": [_ref("tenant_a")]},
        )
        assert _changed(module) is True

    def test_update_servers_same_set_is_noop(self):
        """Order does not matter; same set means no PATCH"""
        module = _module(servers=["tenant_b", "tenant_a"])
        blade = _blade({"acme-s3": _vhost("acme-s3", servers=["tenant_a", "tenant_b"])})
        _run(module, blade)
        blade.patch_object_store_virtual_hosts.assert_not_called()
        assert _changed(module) is False

    def test_update_servers_omitted_leaves_servers_alone(self):
        module = _module(hostname="acme-s3")
        blade = _blade({"acme-s3": _vhost("acme-s3", servers=["tenant_a"])})
        _run(module, blade)
        blade.patch_object_store_virtual_hosts.assert_not_called()
        assert _changed(module) is False

    def test_update_servers_wildcard_is_skipped_with_warning(self):
        """A '*' attachment is a pseudo-server and must never be reconciled"""
        module = _module(name="acme-s3", servers=["tenant_a"])
        blade = _blade({"acme-s3": _vhost("acme-s3", servers=["*"])})
        _run(module, blade)
        blade.patch_object_store_virtual_hosts.assert_not_called()
        module.warn.assert_called_once()
        assert "*" in module.warn.call_args[0][0]
        assert _changed(module) is False

    def test_update_servers_check_mode(self):
        module = _module(check_mode=True, servers=["tenant_a"])
        blade = _blade({"acme-s3": _vhost("acme-s3", servers=["_array_server"])})
        _run(module, blade)
        blade.patch_object_store_virtual_hosts.assert_not_called()
        assert _changed(module) is True

    def test_update_servers_api_error_fails(self):
        module = _module(servers=["tenant_a"])
        blade = _blade({"acme-s3": _vhost("acme-s3", servers=[])})
        blade.quirks["fail_patch"] = lambda body: True
        _run(module, blade)
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "attached servers" in msg and "array error" in msg

    # ---------------- update: rename ----------------

    def test_rename_patches_name_last(self):
        module = _module(hostname="s3.acme.com", rename="acme-object")
        blade = _blade({"acme-s3": _vhost("acme-s3", hostname="acme-s3")})
        _run(module, blade)
        calls = blade.patch_object_store_virtual_hosts.call_args_list
        assert len(calls) == 2
        assert calls[0][1]["object_store_virtual_host"] == {"hostname": "s3.acme.com"}
        assert calls[1] == (
            (),
            {
                "names": ["acme-s3"],
                "object_store_virtual_host": {"name": "acme-object"},
            },
        )
        assert _changed(module) is True

    def test_rename_only(self):
        module = _module(rename="acme-object")
        blade = _blade({"acme-s3": _vhost("acme-s3")})
        _run(module, blade)
        blade.patch_object_store_virtual_hosts.assert_called_once_with(
            names=["acme-s3"], object_store_virtual_host={"name": "acme-object"}
        )
        assert _changed(module) is True

    def test_rename_to_same_name_is_noop(self):
        module = _module(rename="acme-s3")
        blade = _blade({"acme-s3": _vhost("acme-s3")})
        _run(module, blade)
        blade.patch_object_store_virtual_hosts.assert_not_called()
        assert _changed(module) is False

    def test_rename_already_done_is_noop(self):
        """Second run: name is gone, rename target exists -> nothing to do"""
        module = _module(rename="acme-object")
        blade = _blade({"acme-object": _vhost("acme-object")})
        _run(module, blade)
        blade.post_object_store_virtual_hosts.assert_not_called()
        blade.patch_object_store_virtual_hosts.assert_not_called()
        assert _changed(module) is False

    def test_rename_already_done_reconciles_renamed_host(self):
        """Second run with a new hostname: the renamed host is updated in place"""
        module = _module(
            hostname="s3.acme.com", servers=["tenant_a"], rename="acme-object"
        )
        blade = _blade(
            {
                "acme-object": _vhost(
                    "acme-object", hostname="acme-object", servers=["tenant_a"]
                )
            }
        )
        _run(module, blade)
        blade.post_object_store_virtual_hosts.assert_not_called()
        blade.patch_object_store_virtual_hosts.assert_called_once_with(
            names=["acme-object"],
            object_store_virtual_host={"hostname": "s3.acme.com"},
        )
        assert _changed(module) is True

    def test_rename_with_neither_name_creates_the_new_name(self):
        """Neither name exists: the host is created with its new name"""
        module = _module(rename="acme-object")
        blade = _blade()
        _run(module, blade)
        blade.post_object_store_virtual_hosts.assert_called_once_with(
            names=["acme-object"],
            object_store_virtual_host={
                "attached_servers": [_ref(DEFAULT_SERVER)],
                "hostname": "acme-s3",
            },
        )
        blade.patch_object_store_virtual_hosts.assert_not_called()
        assert _changed(module) is True
        assert sorted(blade.hosts) == ["acme-object"]

    def test_rename_check_mode(self):
        module = _module(check_mode=True, rename="acme-object")
        blade = _blade({"acme-s3": _vhost("acme-s3")})
        _run(module, blade)
        blade.patch_object_store_virtual_hosts.assert_not_called()
        assert _changed(module) is True

    def test_rename_api_error_fails(self):
        module = _module(rename="acme-object")
        blade = _blade({"acme-s3": _vhost("acme-s3")})
        blade.quirks["fail_patch"] = lambda body: True
        _run(module, blade)
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "rename to acme-object" in msg and "array error" in msg

    def test_update_with_context(self):
        module = _module(servers=["tenant_a"], context="peer1")
        blade = _blade({"acme-s3": _vhost("acme-s3", servers=[])})
        _run(module, blade)
        blade.patch_object_store_virtual_hosts.assert_called_once_with(
            names=["acme-s3"],
            object_store_virtual_host={"add_attached_servers": [_ref("tenant_a")]},
            context_names=["peer1"],
        )

    # ---------------- reserved host ----------------

    def test_reserved_host_update_warns_and_is_noop(self):
        module = _module(name=RESERVED, servers=["tenant_a"])
        blade = _blade({RESERVED: _vhost(RESERVED, servers=["*"])})
        _run(module, blade)
        blade.patch_object_store_virtual_hosts.assert_not_called()
        module.warn.assert_called_once()
        assert "reserved" in module.warn.call_args[0][0]
        assert _changed(module) is False

    def test_reserved_host_hostname_change_warns_and_is_noop(self):
        module = _module(name=RESERVED, hostname="s3.acme.com")
        blade = _blade({RESERVED: _vhost(RESERVED, servers=["*"])})
        _run(module, blade)
        blade.patch_object_store_virtual_hosts.assert_not_called()
        module.warn.assert_called_once()
        assert "reserved" in module.warn.call_args[0][0]
        assert _changed(module) is False

    def test_reserved_host_rename_warns_and_is_noop(self):
        module = _module(name=RESERVED, rename="acme-object")
        blade = _blade({RESERVED: _vhost(RESERVED, servers=["*"])})
        _run(module, blade)
        blade.patch_object_store_virtual_hosts.assert_not_called()
        module.warn.assert_called_once()
        assert "reserved" in module.warn.call_args[0][0]
        assert _changed(module) is False

    def test_reserved_host_present_without_changes_is_silent(self):
        module = _module(name=RESERVED)
        blade = _blade({RESERVED: _vhost(RESERVED, servers=["*"])})
        _run(module, blade)
        module.warn.assert_not_called()
        assert _changed(module) is False

    def test_reserved_host_delete_warns_and_is_noop(self):
        module = _module(name=RESERVED, state="absent")
        blade = _blade({RESERVED: _vhost(RESERVED, servers=["*"])})
        _run(module, blade)
        blade.delete_object_store_virtual_hosts.assert_not_called()
        module.warn.assert_called_once()
        assert _changed(module) is False

    def test_reserved_host_empty_servers_keeps_its_warning(self):
        """The reserved host is never modified, so it keeps its own handling"""
        module = _module(name=RESERVED, servers=[])
        blade = _blade({RESERVED: _vhost(RESERVED, servers=["*"])})
        _run(module, blade)
        _no_writes(blade)
        module.warn.assert_called_once()
        assert "reserved" in module.warn.call_args[0][0]
        assert _changed(module) is False

    # ---------------- delete ----------------

    def test_delete_existing(self):
        module = _module(state="absent")
        blade = _blade({"acme-s3": _vhost("acme-s3")})
        _run(module, blade)
        blade.delete_object_store_virtual_hosts.assert_called_once_with(
            names=["acme-s3"]
        )
        assert _changed(module) is True

    def test_delete_with_context(self):
        module = _module(state="absent", context="peer1")
        blade = _blade({"acme-s3": _vhost("acme-s3")})
        _run(module, blade)
        blade.delete_object_store_virtual_hosts.assert_called_once_with(
            names=["acme-s3"], context_names=["peer1"]
        )

    def test_delete_missing_is_noop(self):
        module = _module(state="absent")
        blade = _blade()
        _run(module, blade)
        blade.delete_object_store_virtual_hosts.assert_not_called()
        assert _changed(module) is False

    def test_delete_check_mode(self):
        module = _module(check_mode=True, state="absent")
        blade = _blade({"acme-s3": _vhost("acme-s3")})
        _run(module, blade)
        blade.delete_object_store_virtual_hosts.assert_not_called()
        assert _changed(module) is True

    def test_delete_api_error_fails(self):
        module = _module(state="absent")
        blade = _blade({"acme-s3": _vhost("acme-s3")})
        blade.delete_object_store_virtual_hosts.side_effect = None
        blade.delete_object_store_virtual_hosts.return_value = _response(400)
        _run(module, blade)
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "Failed to delete" in msg and "array error" in msg

    def test_delete_serverless_host_is_allowed(self):
        """state=absent is the way out for a host without an attached server"""
        module = _module(state="absent", servers=[])
        blade = _blade({"acme-s3": _vhost("acme-s3", servers=[])})
        _run(module, blade)
        blade.delete_object_store_virtual_hosts.assert_called_once_with(
            names=["acme-s3"]
        )
        assert _changed(module) is True


class TestAttachedServerGuardCreate:
    """A virtual host is never created without an attached server"""

    def test_empty_servers_refused(self):
        module = _module(hostname="s3.acme.com", servers=[])
        blade = _blade()
        _run(module, blade)
        msg = _failure(module)
        assert "empty list" in msg and "at least one object store server" in msg
        assert "state=absent" in msg
        _no_writes(blade)

    def test_empty_servers_refused_in_check_mode(self):
        module = _module(check_mode=True, servers=[])
        blade = _blade()
        _run(module, blade)
        assert "empty list" in _failure(module)
        _no_writes(blade)

    def test_blank_server_name_refused(self):
        module = _module(servers=["tenant_a", " "])
        blade = _blade()
        _run(module, blade)
        assert "empty server name" in _failure(module)
        _no_writes(blade)

    def test_unknown_server_refused_before_the_post(self):
        module = _module(servers=["tenant_a", "no_such_server"])
        blade = _blade()
        _run(module, blade)
        msg = _failure(module)
        assert "was not created" in msg and "no_such_server" in msg
        blade.get_servers.assert_called_once_with(names=["tenant_a", "no_such_server"])
        _no_writes(blade)

    def test_unknown_server_refused_in_check_mode(self):
        module = _module(check_mode=True, servers=["no_such_server"])
        blade = _blade()
        _run(module, blade)
        assert "was not created" in _failure(module)
        _no_writes(blade)

    def test_server_lookup_returning_too_few_refused(self):
        """A 200 that does not list every requested server is not trusted"""
        module = _module(servers=["tenant_a", "tenant_b"])
        blade = _blade()
        blade.get_servers.side_effect = None
        blade.get_servers.return_value = _response(200, _server_refs(["tenant_a"]))
        _run(module, blade)
        assert "could not all be found" in _failure(module)
        _no_writes(blade)

    def test_array_default_server_missing_refused(self):
        module = _module(hostname="s3.acme.com")
        blade = _blade(servers=("tenant_a",))
        _run(module, blade)
        msg = _failure(module)
        assert DEFAULT_SERVER in msg and "Pass servers" in msg
        _no_writes(blade)

    def test_array_default_server_lookup_error_is_reported(self):
        """The look-up was refused: the array error is part of the message"""
        module = _module()
        blade = _blade(servers=())
        _run(module, blade)
        msg = _failure(module)
        assert DEFAULT_SERVER in msg and "Pass servers" in msg
        assert msg.endswith("Error: " + NO_SERVER)
        _no_writes(blade)

    def test_array_default_server_not_listed_refused(self):
        """A 200 that lists no server is not trusted either"""
        module = _module()
        blade = _blade()
        blade.get_servers.side_effect = None
        blade.get_servers.return_value = _response(200, items=[])
        _run(module, blade)
        msg = _failure(module)
        assert DEFAULT_SERVER in msg and msg.endswith("at least one server.")
        _no_writes(blade)

    def test_array_default_server_missing_refused_in_check_mode(self):
        module = _module(check_mode=True)
        blade = _blade(servers=())
        _run(module, blade)
        assert "Pass servers" in _failure(module)
        _no_writes(blade)

    def test_realm_without_default_server_refused(self):
        """The array would create this host with nothing attached"""
        module = _module(name="tenant1::acme-s3", hostname="s3.acme.com")
        blade = _blade(realm_defaults={"tenant1": None})
        _run(module, blade)
        msg = _failure(module)
        assert "realm tenant1 has no default object store server" in msg
        assert "Pass servers" in msg and "default_object_server" in msg
        blade.get_realms_defaults.assert_called_once_with(realm_names=["tenant1"])
        _no_writes(blade)

    def test_realm_without_default_server_refused_in_check_mode(self):
        module = _module(
            check_mode=True, name="tenant1::acme-s3", hostname="s3.acme.com"
        )
        blade = _blade(realm_defaults={"tenant1": None})
        _run(module, blade)
        assert "has no default object store server" in _failure(module)
        _no_writes(blade)

    def test_realm_without_defaults_entry_refused(self):
        module = _module(name="tenant1::acme-s3", hostname="s3.acme.com")
        blade = _blade()
        blade.get_realms_defaults.side_effect = None
        blade.get_realms_defaults.return_value = _response(200, items=[])
        _run(module, blade)
        assert "has no default object store server" in _failure(module)
        _no_writes(blade)

    def test_realm_defaults_unreadable_refused(self):
        module = _module(name="nosuchrealm::acme-s3", hostname="s3.acme.com")
        blade = _blade()
        _run(module, blade)
        msg = _failure(module)
        assert "could not be read" in msg and "array error" in msg
        _no_writes(blade)

    def test_realm_default_server_not_found_refused(self):
        module = _module(name="tenant1::acme-s3", hostname="s3.acme.com")
        blade = _blade(realm_defaults={"tenant1": "tenant1::gone"})
        _run(module, blade)
        msg = _failure(module)
        assert "tenant1::gone was not found" in msg
        _no_writes(blade)

    def test_realm_default_server_is_named_in_the_post(self):
        module = _module(name="tenant1::acme-s3", hostname="s3.acme.com")
        blade = _blade(realm_defaults={"tenant1": "tenant1::s3srv"})
        _run(module, blade)
        blade.post_object_store_virtual_hosts.assert_called_once_with(
            names=["tenant1::acme-s3"],
            object_store_virtual_host={
                "hostname": "s3.acme.com",
                "attached_servers": [_ref("tenant1::s3srv")],
            },
        )
        assert _changed(module) is True
        assert _attached(blade, "tenant1::acme-s3") == ["tenant1::s3srv"]

    def test_realm_default_lookup_in_check_mode_reports_changed(self):
        module = _module(
            check_mode=True, name="tenant1::acme-s3", hostname="s3.acme.com"
        )
        blade = _blade(realm_defaults={"tenant1": "tenant1::s3srv"})
        _run(module, blade)
        blade.get_realms_defaults.assert_called_once_with(realm_names=["tenant1"])
        _no_writes(blade)
        assert _changed(module) is True

    def test_realm_explicit_servers_need_no_default(self):
        module = _module(
            name="tenant1::acme-s3", hostname="s3.acme.com", servers=["tenant1::s3srv2"]
        )
        blade = _blade(realm_defaults={"tenant1": None})
        _run(module, blade)
        blade.get_realms_defaults.assert_not_called()
        blade.get_servers.assert_called_once_with(names=["tenant1::s3srv2"])
        assert _changed(module) is True
        assert _attached(blade, "tenant1::acme-s3") == ["tenant1::s3srv2"]

    def test_default_lookups_use_the_context(self):
        module = _module(
            name="tenant1::acme-s3", hostname="s3.acme.com", context="peer1"
        )
        blade = _blade(realm_defaults={"tenant1": "tenant1::s3srv"})
        _run(module, blade)
        blade.get_realms_defaults.assert_called_once_with(
            realm_names=["tenant1"], context_names=["peer1"]
        )
        blade.get_servers.assert_called_once_with(
            names=["tenant1::s3srv"], context_names=["peer1"]
        )
        assert _changed(module) is True

    def test_empty_request_refused_without_the_parameter_check(self):
        """Second line of defence: no POST is built without a server to attach"""
        module = _module(servers=[])
        blade = _blade()
        with patch(MOD + "._validate_servers"):
            _run(module, blade)
        msg = _failure(module)
        assert "was not created" in msg and "at least one object store server" in msg
        _no_writes(blade)

    def test_duplicate_servers_are_sent_once(self):
        module = _module(servers=["tenant_a", "tenant_b", "tenant_a"])
        blade = _blade()
        _run(module, blade)
        blade.post_object_store_virtual_hosts.assert_called_once_with(
            names=["acme-s3"],
            object_store_virtual_host={
                "attached_servers": [_ref("tenant_a"), _ref("tenant_b")]
            },
        )
        blade.get_servers.assert_called_once_with(names=["tenant_a", "tenant_b"])

    def test_servers_that_differ_only_in_case_are_sent_once(self):
        """Server names are not case sensitive on the array"""
        module = _module(servers=["tenant_a", "Tenant_A", "tenant_b"])
        blade = _blade()
        _run(module, blade)
        blade.get_servers.assert_called_once_with(names=["tenant_a", "tenant_b"])
        blade.post_object_store_virtual_hosts.assert_called_once_with(
            names=["acme-s3"],
            object_store_virtual_host={
                "attached_servers": [_ref("tenant_a"), _ref("tenant_b")]
            },
        )
        assert _changed(module) is True

    def test_wildcard_is_left_to_the_array(self):
        module = _module(servers=["*"])
        blade = _blade()
        _run(module, blade)
        blade.get_servers.assert_not_called()
        blade.post_object_store_virtual_hosts.assert_called_once_with(
            names=["acme-s3"],
            object_store_virtual_host={"attached_servers": [_ref("*")]},
        )
        # the look-up, then the result is read back like any other create
        assert blade.get_object_store_virtual_hosts.call_count == 2
        blade.delete_object_store_virtual_hosts.assert_not_called()
        assert _changed(module) is True

    def test_old_api_create_is_unchanged(self):
        """Before REST 2.20 there are no attached servers and nothing to look up"""
        module = _module()
        blade = _blade()
        _run(module, blade, api_version="2.19")
        blade.get_servers.assert_not_called()
        blade.get_realms_defaults.assert_not_called()
        blade.post_object_store_virtual_hosts.assert_called_once_with(names=["acme-s3"])
        blade.delete_object_store_virtual_hosts.assert_not_called()
        assert _changed(module) is True

    # ---------------- read-back after create ----------------

    def test_created_host_is_read_back(self):
        module = _module(servers=["tenant_a"])
        blade = _blade()
        _run(module, blade)
        calls = [
            call[1].get("names")
            for call in blade.get_object_store_virtual_hosts.call_args_list
        ]
        # lookup, read-back after the POST
        assert calls == [["acme-s3"], ["acme-s3"]]
        blade.delete_object_store_virtual_hosts.assert_not_called()
        assert _changed(module) is True

    def test_host_created_without_server_is_deleted_again(self):
        module = _module(servers=["tenant_a"])
        blade = _blade()
        blade.quirks["post_without_servers"] = True
        _run(module, blade)
        msg = _failure(module)
        assert "deleted again" in msg and "at least one object store server" in msg
        blade.delete_object_store_virtual_hosts.assert_called_once_with(
            names=["acme-s3"]
        )
        assert "acme-s3" not in blade.hosts

    def test_host_that_cannot_be_read_back_is_deleted_again(self):
        module = _module(servers=["tenant_a"], context="peer1")
        blade = _blade()
        blade.quirks["hidden"] = ("acme-s3",)
        _run(module, blade)
        assert "deleted again" in _failure(module)
        blade.delete_object_store_virtual_hosts.assert_called_once_with(
            names=["acme-s3"], context_names=["peer1"]
        )

    def test_failed_delete_after_create_is_reported(self):
        module = _module(servers=["tenant_a"])
        blade = _blade()
        blade.quirks["post_without_servers"] = True
        blade.delete_object_store_virtual_hosts.side_effect = None
        blade.delete_object_store_virtual_hosts.return_value = _response(400)
        _run(module, blade)
        msg = _failure(module)
        assert "deleting it again failed" in msg and "array error" in msg
        assert "Attach a server to it or delete it" in msg

    # ---------------- a create request that fails ----------------

    def test_failed_create_looks_for_a_leftover_host(self):
        """Nothing was created: only the array error is reported"""
        module = _module(servers=["tenant_a"])
        blade = _blade()
        blade.quirks["post_fails"] = "nothing"
        _run(module, blade)
        assert _failure(module) == (
            "Failed to add Object Store Virtual Host acme-s3. Error: array error"
        )
        calls = [
            call[1].get("names")
            for call in blade.get_object_store_virtual_hosts.call_args_list
        ]
        # lookup, look-up after the failed POST
        assert calls == [["acme-s3"], ["acme-s3"]]
        blade.patch_object_store_virtual_hosts.assert_not_called()
        blade.delete_object_store_virtual_hosts.assert_not_called()

    def test_failed_create_that_left_an_attached_host_only_reports(self):
        module = _module(servers=["tenant_a"])
        blade = _blade()
        blade.quirks["post_fails"] = "left_attached"
        _run(module, blade)
        assert _failure(module) == (
            "Failed to add Object Store Virtual Host acme-s3. Error: array error"
        )
        blade.patch_object_store_virtual_hosts.assert_not_called()
        blade.delete_object_store_virtual_hosts.assert_not_called()
        assert _attached(blade, "acme-s3") == ["tenant_a"]

    def test_failed_create_that_left_a_serverless_host_attaches_its_servers(self):
        """Should be impossible: the POST fails but leaves a host with no server"""
        module = _module(servers=["tenant_a", "tenant_b"], context="peer1")
        blade = _blade()
        blade.quirks["post_fails"] = "left_empty"
        _run(module, blade)
        msg = _failure(module)
        assert "was found without an attached server" in msg
        assert "tenant_a, tenant_b was attached to it" in msg
        assert "at least one object store server" in msg
        assert msg.endswith("Error: array error")
        blade.patch_object_store_virtual_hosts.assert_called_once_with(
            names=["acme-s3"],
            object_store_virtual_host={
                "add_attached_servers": [_ref("tenant_a"), _ref("tenant_b")]
            },
            context_names=["peer1"],
        )
        # a failed request does not prove the host is this task's: never deleted
        blade.delete_object_store_virtual_hosts.assert_not_called()
        assert _attached(blade, "acme-s3") == ["tenant_a", "tenant_b"]

    def test_failed_create_without_servers_attaches_the_default_server(self):
        module = _module(name="tenant1::acme-s3", hostname="s3.acme.com")
        blade = _blade(realm_defaults={"tenant1": "tenant1::s3srv"})
        blade.quirks["post_fails"] = "left_empty"
        _run(module, blade)
        assert "tenant1::s3srv was attached to it" in _failure(module)
        assert _bodies(blade) == [{"add_attached_servers": [_ref("tenant1::s3srv")]}]
        assert _attached(blade, "tenant1::acme-s3") == ["tenant1::s3srv"]

    def test_failed_create_whose_repair_fails_is_reported(self):
        module = _module(servers=["tenant_a"])
        blade = _blade()
        blade.quirks["post_fails"] = "left_empty"
        blade.quirks["fail_patch"] = lambda body: True
        _run(module, blade)
        msg = _failure(module)
        assert "attaching one failed" in msg
        assert "Attach a server to it or delete it" in msg
        assert msg.endswith("Error: array error")
        blade.delete_object_store_virtual_hosts.assert_not_called()
        assert "acme-s3" in blade.hosts

    def test_failed_create_whose_repair_took_no_effect_is_reported(self):
        module = _module(servers=["tenant_a"])
        blade = _blade()
        blade.quirks["post_fails"] = "left_empty"
        blade.quirks["ignore_attach"] = True
        _run(module, blade)
        msg = _failure(module)
        assert "attaching one failed" in msg
        assert "Attach a server to it or delete it" in msg
        assert len(_bodies(blade)) == 1

    def test_failed_create_on_old_api_is_unchanged(self):
        """Before REST 2.20 a failed create is reported and nothing is read"""
        module = _module()
        blade = _blade()
        blade.quirks["post_fails"] = "nothing"
        _run(module, blade, api_version="2.19")
        assert _failure(module) == (
            "Failed to add Object Store Virtual Host acme-s3. Error: array error"
        )
        # the lookup only
        assert blade.get_object_store_virtual_hosts.call_count == 1
        blade.patch_object_store_virtual_hosts.assert_not_called()


class TestAttachedServerGuardUpdate:
    """The last server is never detached from a virtual host"""

    # ---------------- refusals ----------------

    def test_empty_servers_refused(self):
        module = _module(servers=[])
        blade = _blade(
            {"acme-s3": _vhost("acme-s3", servers=["_array_server", "tenant_a"])}
        )
        _run(module, blade)
        msg = _failure(module)
        assert "empty list" in msg and "at least one object store server" in msg
        assert "state=absent" in msg
        _no_writes(blade)
        assert _attached(blade, "acme-s3") == ["_array_server", "tenant_a"]

    def test_empty_servers_refused_in_check_mode(self):
        module = _module(check_mode=True, servers=[])
        blade = _blade({"acme-s3": _vhost("acme-s3", servers=["tenant_a"])})
        _run(module, blade)
        assert "empty list" in _failure(module)
        _no_writes(blade)

    def test_empty_servers_refused_on_host_without_server(self):
        module = _module(servers=[])
        blade = _blade({"acme-s3": _vhost("acme-s3", servers=[])})
        _run(module, blade)
        assert "empty list" in _failure(module)
        _no_writes(blade)

    def test_empty_servers_refused_on_wildcard_host(self):
        module = _module(servers=[])
        blade = _blade({"acme-s3": _vhost("acme-s3", servers=["*"])})
        _run(module, blade)
        assert "empty list" in _failure(module)
        _no_writes(blade)

    def test_empty_servers_refused_through_rename_fallback(self):
        """name is gone, rename exists: the renamed host is guarded as well"""
        module = _module(name="acme-old", rename="acme-s3", servers=[])
        blade = _blade({"acme-s3": _vhost("acme-s3", servers=["tenant_a"])})
        _run(module, blade)
        assert "empty list" in _failure(module)
        _no_writes(blade)
        assert _attached(blade, "acme-s3") == ["tenant_a"]

    def test_blank_server_name_refused(self):
        module = _module(servers=[""])
        blade = _blade({"acme-s3": _vhost("acme-s3", servers=["tenant_a"])})
        _run(module, blade)
        assert "empty server name" in _failure(module)
        _no_writes(blade)

    def test_empty_result_refused_without_the_parameter_check(self):
        """Second line of defence: the computed result is refused when empty"""
        module = _module(servers=[])
        blade = _blade({"acme-s3": _vhost("acme-s3", servers=["tenant_a"])})
        with patch(MOD + "._validate_servers"):
            _run(module, blade)
        msg = _failure(module)
        assert "Detaching tenant_a would leave" in msg and "state=absent" in msg
        _no_writes(blade)

    def test_empty_result_refused_without_the_parameter_check_in_check_mode(self):
        module = _module(check_mode=True, servers=[])
        blade = _blade({"acme-s3": _vhost("acme-s3", servers=["tenant_a"])})
        with patch(MOD + "._validate_servers"):
            _run(module, blade)
        assert "would leave" in _failure(module)
        _no_writes(blade)

    # ---------------- attach before detach ----------------

    def test_swap_attaches_before_it_detaches(self):
        module = _module(servers=["tenant_b", "tenant_c"])
        blade = _blade({"acme-s3": _vhost("acme-s3", servers=["tenant_a", "tenant_b"])})
        _run(module, blade)
        assert _bodies(blade) == [
            {"add_attached_servers": [_ref("tenant_c")]},
            {"remove_attached_servers": [_ref("tenant_a")]},
        ]
        assert _changed(module) is True
        assert _attached(blade, "acme-s3") == ["tenant_b", "tenant_c"]

    def test_full_swap_never_empties_the_host(self):
        """Replace the only server: the new one is attached first"""
        seen = []
        module = _module(servers=["tenant_b"])
        blade = _blade({"acme-s3": _vhost("acme-s3", servers=["tenant_a"])})
        inner = blade.patch_object_store_virtual_hosts.side_effect

        def _recording_patch(**kwargs):
            res = inner(**kwargs)
            seen.append(_attached(blade, "acme-s3"))
            return res

        blade.patch_object_store_virtual_hosts.side_effect = _recording_patch
        _run(module, blade)
        assert seen == [["tenant_a", "tenant_b"], ["tenant_b"]]
        assert _changed(module) is True

    def test_detach_keeping_one_server(self):
        module = _module(servers=["tenant_a"])
        blade = _blade({"acme-s3": _vhost("acme-s3", servers=["tenant_a", "tenant_b"])})
        _run(module, blade)
        assert _bodies(blade) == [{"remove_attached_servers": [_ref("tenant_b")]}]
        # lookup, the read right before the detach, the read-back after it
        assert blade.get_object_store_virtual_hosts.call_count == 3
        assert _changed(module) is True
        assert _attached(blade, "acme-s3") == ["tenant_a"]

    def test_same_server_in_another_case_is_not_a_change(self):
        """Not attached as a new server and then detached as the old one"""
        module = _module(servers=["TENANT_A"])
        blade = _blade({"acme-s3": _vhost("acme-s3", servers=["tenant_a"])})
        _run(module, blade)
        _no_writes(blade)
        assert _changed(module) is False

    def test_same_server_in_another_case_is_not_a_change_in_check_mode(self):
        module = _module(check_mode=True, servers=["Tenant_A", "tenant_B"])
        blade = _blade({"acme-s3": _vhost("acme-s3", servers=["tenant_a", "tenant_b"])})
        _run(module, blade)
        _no_writes(blade)
        assert _changed(module) is False

    def test_delta_ignores_case(self):
        module = _module(servers=["Tenant_A", "tenant_c", "TENANT_C"])
        blade = _blade({"acme-s3": _vhost("acme-s3", servers=["tenant_a", "tenant_b"])})
        _run(module, blade)
        assert _bodies(blade) == [
            {"add_attached_servers": [_ref("tenant_c")]},
            {"remove_attached_servers": [_ref("tenant_b")]},
        ]
        assert _changed(module) is True
        assert _attached(blade, "acme-s3") == ["tenant_a", "tenant_c"]

    def test_detach_check_ignores_case(self):
        """The only server left is the one to detach, reported in another case"""
        module = _module(servers=["tenant_a"])
        blade = _blade({"acme-s3": _vhost("acme-s3", servers=["tenant_a", "tenant_b"])})
        inner = blade.get_object_store_virtual_hosts.side_effect
        reads = []

        def _get_then_lose_tenant_a(**kwargs):
            res = inner(**kwargs)
            reads.append(kwargs)
            if len(reads) == 1:
                blade.hosts["acme-s3"] = _vhost("acme-s3", servers=["Tenant_B"])
            return res

        blade.get_object_store_virtual_hosts.side_effect = _get_then_lose_tenant_a
        _run(module, blade)
        msg = _failure(module)
        assert "would leave" in msg and "nothing was detached" in msg
        blade.patch_object_store_virtual_hosts.assert_not_called()

    def test_detach_not_sent_when_attach_took_no_effect(self):
        """The array answers 200 to the attach but attaches nothing"""
        module = _module(servers=["tenant_b"])
        blade = _blade({"acme-s3": _vhost("acme-s3", servers=["tenant_a"])})
        blade.quirks["ignore_attach"] = True
        _run(module, blade)
        msg = _failure(module)
        assert "would leave" in msg and "nothing was detached" in msg
        assert _bodies(blade) == [{"add_attached_servers": [_ref("tenant_b")]}]
        assert _attached(blade, "acme-s3") == ["tenant_a"]

    def test_detach_not_sent_when_host_cannot_be_read_again(self):
        module = _module(servers=["tenant_b"])
        blade = _blade({"acme-s3": _vhost("acme-s3", servers=["tenant_a"])})
        inner = blade.patch_object_store_virtual_hosts.side_effect

        def _patch_then_hide(**kwargs):
            res = inner(**kwargs)
            blade.quirks["hidden"] = ("acme-s3",)
            return res

        blade.patch_object_store_virtual_hosts.side_effect = _patch_then_hide
        _run(module, blade)
        msg = _failure(module)
        assert "could not be read again" in msg and "nothing was detached" in msg
        assert _bodies(blade) == [{"add_attached_servers": [_ref("tenant_b")]}]
        assert _attached(blade, "acme-s3") == ["tenant_a", "tenant_b"]

    def test_detach_not_sent_when_another_change_removed_the_rest(self):
        """The host lost its other server after the module first read it"""
        module = _module(servers=["tenant_a"])
        blade = _blade({"acme-s3": _vhost("acme-s3", servers=["tenant_a", "tenant_b"])})
        inner = blade.get_object_store_virtual_hosts.side_effect
        reads = []

        def _get_then_lose_tenant_a(**kwargs):
            res = inner(**kwargs)
            reads.append(kwargs)
            if len(reads) == 1:
                # another client detaches tenant_a right after the first read
                blade.hosts["acme-s3"] = _vhost("acme-s3", servers=["tenant_b"])
            return res

        blade.get_object_store_virtual_hosts.side_effect = _get_then_lose_tenant_a
        _run(module, blade)
        msg = _failure(module)
        assert "would leave" in msg and "nothing was detached" in msg
        blade.patch_object_store_virtual_hosts.assert_not_called()
        assert _attached(blade, "acme-s3") == ["tenant_b"]

    def test_failed_attach_detaches_nothing(self):
        module = _module(servers=["tenant_b"])
        blade = _blade({"acme-s3": _vhost("acme-s3", servers=["tenant_a"])})
        blade.quirks["fail_patch"] = lambda body: "add_attached_servers" in body
        _run(module, blade)
        msg = _failure(module)
        assert "attach tenant_b" in msg and "array error" in msg
        assert len(_bodies(blade)) == 1
        assert _attached(blade, "acme-s3") == ["tenant_a"]

    def test_failed_detach_leaves_the_host_attached(self):
        module = _module(servers=["tenant_b"])
        blade = _blade({"acme-s3": _vhost("acme-s3", servers=["tenant_a"])})
        blade.quirks["fail_patch"] = lambda body: "remove_attached_servers" in body
        _run(module, blade)
        msg = _failure(module)
        assert "detach tenant_a" in msg and "array error" in msg
        assert _attached(blade, "acme-s3") == ["tenant_a", "tenant_b"]

    def test_servers_hostname_rename_in_order(self):
        """attach, detach, hostname, rename: all on the old name"""
        module = _module(
            hostname="s3.acme.com", servers=["tenant_b"], rename="acme-object"
        )
        blade = _blade(
            {"acme-s3": _vhost("acme-s3", hostname="acme-s3", servers=["tenant_a"])}
        )
        _run(module, blade)
        calls = blade.patch_object_store_virtual_hosts.call_args_list
        assert _bodies(blade) == [
            {"add_attached_servers": [_ref("tenant_b")]},
            {"remove_attached_servers": [_ref("tenant_a")]},
            {"hostname": "s3.acme.com"},
            {"name": "acme-object"},
        ]
        assert all(c[1]["names"] == ["acme-s3"] for c in calls)
        assert _changed(module) is True
        assert _attached(blade, "acme-object") == ["tenant_b"]

    # ---------------- existing host without an attached server ----------------

    def test_host_without_server_hostname_change_refused(self):
        module = _module(hostname="s3.acme.com")
        blade = _blade({"acme-s3": _vhost("acme-s3", servers=[])})
        _run(module, blade)
        msg = _failure(module)
        assert "has no attached server" in msg and "servers" in msg
        assert "state=absent" in msg
        _no_writes(blade)

    def test_host_without_server_hostname_change_refused_in_check_mode(self):
        module = _module(check_mode=True, hostname="s3.acme.com")
        blade = _blade({"acme-s3": _vhost("acme-s3", servers=[])})
        _run(module, blade)
        assert "has no attached server" in _failure(module)
        _no_writes(blade)

    def test_host_without_server_rename_refused(self):
        module = _module(rename="acme-object")
        blade = _blade({"acme-s3": _vhost("acme-s3", servers=[])})
        _run(module, blade)
        assert "has no attached server" in _failure(module)
        _no_writes(blade)

    def test_host_without_server_and_nothing_to_do_warns(self):
        module = _module()
        blade = _blade({"acme-s3": _vhost("acme-s3", servers=[])})
        _run(module, blade)
        _no_writes(blade)
        module.warn.assert_called_once()
        assert "has no attached server" in module.warn.call_args[0][0]
        assert _changed(module) is False

    def test_host_without_server_is_attached_before_other_changes(self):
        module = _module(hostname="s3.acme.com", servers=["tenant_a"])
        blade = _blade({"acme-s3": _vhost("acme-s3", servers=[])})
        _run(module, blade)
        assert _bodies(blade) == [
            {"add_attached_servers": [_ref("tenant_a")]},
            {"hostname": "s3.acme.com"},
        ]
        module.warn.assert_not_called()
        assert _changed(module) is True

    def test_old_api_host_is_not_judged(self):
        """Before REST 2.20 a host has no attached servers; nothing to warn about"""
        vhost = Mock(spec=["name"])
        vhost.name = "acme-s3"
        module = _module()
        blade = _blade({"acme-s3": vhost})
        _run(module, blade, api_version="2.19")
        _no_writes(blade)
        module.warn.assert_not_called()
        assert _changed(module) is False

    # ---------------- read-back after a server change ----------------

    def test_server_change_is_read_back(self):
        module = _module(servers=["tenant_a", "tenant_b"])
        blade = _blade({"acme-s3": _vhost("acme-s3", servers=["tenant_a"])})
        _run(module, blade)
        # lookup, then the read-back after the attach
        assert blade.get_object_store_virtual_hosts.call_count == 2
        assert _changed(module) is True

    def test_host_left_without_server_gets_previous_servers_back(self):
        """Should be impossible: the detach removes every server on the array"""
        module = _module(servers=["tenant_a"])
        blade = _blade({"acme-s3": _vhost("acme-s3", servers=["tenant_a", "tenant_b"])})
        blade.quirks["detach_drops_all"] = True
        _run(module, blade)
        msg = _failure(module)
        assert "had no attached server" in msg
        assert "tenant_a, tenant_b was attached again" in msg
        assert _bodies(blade) == [
            {"remove_attached_servers": [_ref("tenant_b")]},
            {"add_attached_servers": [_ref("tenant_a"), _ref("tenant_b")]},
        ]
        assert _attached(blade, "acme-s3") == ["tenant_a", "tenant_b"]
        blade.delete_object_store_virtual_hosts.assert_not_called()

    def test_repair_falls_back_to_the_requested_servers(self):
        module = _module(servers=["tenant_a"])
        blade = _blade({"acme-s3": _vhost("acme-s3", servers=["tenant_a", "tenant_b"])})
        blade.quirks["detach_drops_all"] = True
        blade.quirks["fail_patch"] = lambda body: body.get("add_attached_servers") == [
            _ref("tenant_a"),
            _ref("tenant_b"),
        ]
        _run(module, blade)
        msg = _failure(module)
        assert "tenant_a was attached again" in msg
        assert _attached(blade, "acme-s3") == ["tenant_a"]
        blade.delete_object_store_virtual_hosts.assert_not_called()

    def test_repair_attaches_one_server_when_the_lists_cannot_be_attached(self):
        """tenant_a no longer exists: tenant_b is attached again on its own"""
        module = _module(servers=["tenant_a"])
        blade = _blade({"acme-s3": _vhost("acme-s3", servers=["tenant_a", "tenant_b"])})
        blade.quirks["detach_drops_all"] = True
        blade.quirks["fail_patch"] = lambda body: _ref("tenant_a") in body.get(
            "add_attached_servers", []
        )
        _run(module, blade)
        msg = _failure(module)
        assert "tenant_b was attached again" in msg
        assert _bodies(blade) == [
            {"remove_attached_servers": [_ref("tenant_b")]},
            {"add_attached_servers": [_ref("tenant_a"), _ref("tenant_b")]},
            {"add_attached_servers": [_ref("tenant_a")]},
            {"add_attached_servers": [_ref("tenant_b")]},
        ]
        assert _attached(blade, "acme-s3") == ["tenant_b"]
        blade.delete_object_store_virtual_hosts.assert_not_called()

    def test_failed_repair_is_reported_and_host_is_kept(self):
        module = _module(servers=["tenant_a"])
        blade = _blade({"acme-s3": _vhost("acme-s3", servers=["tenant_a", "tenant_b"])})
        blade.quirks["detach_drops_all"] = True
        blade.quirks["fail_patch"] = lambda body: "add_attached_servers" in body
        _run(module, blade)
        msg = _failure(module)
        assert "has no attached server" in msg and "attaching one again failed" in msg
        assert "Attach a server to it or delete it" in msg
        blade.delete_object_store_virtual_hosts.assert_not_called()
        assert "acme-s3" in blade.hosts

    def test_unreadable_host_after_server_change_fails(self):
        module = _module(servers=["tenant_a", "tenant_b"])
        blade = _blade({"acme-s3": _vhost("acme-s3", servers=["tenant_a"])})
        inner = blade.patch_object_store_virtual_hosts.side_effect

        def _patch_then_hide(**kwargs):
            res = inner(**kwargs)
            blade.quirks["hidden"] = ("acme-s3",)
            return res

        blade.patch_object_store_virtual_hosts.side_effect = _patch_then_hide
        _run(module, blade)
        assert "could not be read back" in _failure(module)
        blade.delete_object_store_virtual_hosts.assert_not_called()


BOTH_MODES = pytest.mark.parametrize("check_mode", [False, True])


def _namesakes():
    """The same leaf name at array level and in a realm, as the array allows."""
    return {
        "acme-s3": _vhost("acme-s3", hostname="b.acme.com", servers=["tenant_a"]),
        "tenant1::acme-s3": _vhost(
            "tenant1::acme-s3", hostname="a.acme.com", servers=["tenant1::s3srv"]
        ),
    }


def _untouched(blade):
    """Neither namesake was written to."""
    _no_writes(blade)
    assert blade.hosts["acme-s3"].hostname == "b.acme.com"
    assert _attached(blade, "acme-s3") == ["tenant_a"]
    assert blade.hosts["tenant1::acme-s3"].hostname == "a.acme.com"
    assert _attached(blade, "tenant1::acme-s3") == ["tenant1::s3srv"]


class TestRenameScope:
    """A rename never leaves the scope of the virtual host it names"""

    @BOTH_MODES
    def test_rename_out_of_the_realm_with_an_empty_realm_refused(self, check_mode):
        """Refused before the first read, so nothing is applied on the way"""
        module = _module(
            check_mode=check_mode,
            name="tenant1::acme-s3",
            rename="::acme-object",
            hostname="new.acme.com",
            servers=["tenant1::s3srv", "tenant1::s3srv2"],
        )
        blade = _blade(_namesakes())
        _run(module, blade)
        msg = _failure(module)
        assert "cannot move a virtual host into or out of a realm" in msg
        assert "tenant1::acme-s3 to ::acme-object" in msg
        assert "Give the new name as tenant1::<name> or without a realm" in msg
        blade.get_object_store_virtual_hosts.assert_not_called()
        _untouched(blade)

    @BOTH_MODES
    def test_rename_into_a_realm_refused(self, check_mode):
        module = _module(
            check_mode=check_mode,
            name="acme-s3",
            rename="tenant1::acme-object",
            hostname="new.acme.com",
        )
        blade = _blade(_namesakes())
        _run(module, blade)
        msg = _failure(module)
        assert "cannot move a virtual host into or out of a realm" in msg
        assert "Give the new name without a realm" in msg
        blade.get_object_store_virtual_hosts.assert_not_called()
        _untouched(blade)

    @BOTH_MODES
    def test_rename_into_another_realm_refused(self, check_mode):
        module = _module(
            check_mode=check_mode,
            name="tenant1::acme-s3",
            rename="tenant2::acme-s3",
        )
        blade = _blade(_namesakes())
        _run(module, blade)
        assert "Give the new name as tenant1::<name>" in _failure(module)
        _untouched(blade)

    @BOTH_MODES
    def test_rename_already_done_does_not_adopt_the_array_level_namesake(
        self, check_mode
    ):
        """name is absent in the realm; the bare new name is a host at array level

        The new name is looked up in the realm of name only. Nothing has that
        name there, so the task is a create of the new name in the realm, and
        the array-level host of the new name is neither read nor changed.
        """
        hosts = _namesakes()
        del hosts["tenant1::acme-s3"]
        module = _module(
            check_mode=check_mode,
            name="tenant1::gone",
            rename="acme-s3",
            hostname="x.acme.com",
            servers=["tenant1::s3srv"],
        )
        blade = _blade(hosts)
        _run(module, blade)
        looked_up = [
            call[1]["names"]
            for call in blade.get_object_store_virtual_hosts.call_args_list[:2]
        ]
        assert looked_up == [["tenant1::gone"], ["tenant1::acme-s3"]]
        assert _changed(module) is True
        blade.patch_object_store_virtual_hosts.assert_not_called()
        blade.delete_object_store_virtual_hosts.assert_not_called()
        assert blade.hosts["acme-s3"].hostname == "b.acme.com"
        assert _attached(blade, "acme-s3") == ["tenant_a"]
        if check_mode:
            blade.post_object_store_virtual_hosts.assert_not_called()
            assert sorted(blade.hosts) == ["acme-s3"]
        else:
            blade.post_object_store_virtual_hosts.assert_called_once_with(
                names=["tenant1::acme-s3"],
                object_store_virtual_host={
                    "hostname": "x.acme.com",
                    "attached_servers": [_ref("tenant1::s3srv")],
                },
            )
            assert sorted(blade.hosts) == ["acme-s3", "tenant1::acme-s3"]

    @BOTH_MODES
    def test_rename_already_done_does_not_adopt_the_realm_namesake(self, check_mode):
        """name is absent at array level; rename is another host in a realm"""
        module = _module(
            check_mode=check_mode,
            name="gone",
            rename="tenant1::acme-s3",
            hostname="y.acme.com",
            servers=["tenant1::s3srv"],
        )
        blade = _blade(_namesakes())
        _run(module, blade)
        assert "into or out of a realm" in _failure(module)
        _untouched(blade)

    @BOTH_MODES
    def test_rename_already_done_does_not_adopt_a_host_of_another_realm(
        self, check_mode
    ):
        module = _module(
            check_mode=check_mode,
            name="tenant2::gone",
            rename="tenant1::acme-s3",
            hostname="z.acme.com",
            servers=["tenant1::s3srv"],
        )
        blade = _blade(_namesakes())
        _run(module, blade)
        assert "Give the new name as tenant2::<name>" in _failure(module)
        _untouched(blade)

    def test_rename_within_the_realm(self):
        module = _module(name="tenant1::acme-s3", rename="tenant1::acme-object")
        blade = _blade(_namesakes())
        _run(module, blade)
        blade.patch_object_store_virtual_hosts.assert_called_once_with(
            names=["tenant1::acme-s3"],
            object_store_virtual_host={"name": "tenant1::acme-object"},
        )
        assert _changed(module) is True
        assert sorted(blade.hosts) == ["acme-s3", "tenant1::acme-object"]

    def test_rename_within_the_realm_already_done_is_noop(self):
        """Second run: the look-up of the new name stays in the realm"""
        module = _module(
            name="tenant1::acme-old",
            rename="tenant1::acme-s3",
            hostname="a.acme.com",
            servers=["tenant1::s3srv"],
        )
        blade = _blade(_namesakes())
        _run(module, blade)
        _untouched(blade)
        assert _changed(module) is False

    def test_rename_sends_the_realm_as_the_array_spells_it(self):
        """The array refuses a new name whose realm is spelled differently"""
        module = _module(name="TENANT1::acme-s3", rename="Tenant1::Acme-Object")
        blade = _blade(_namesakes())
        _run(module, blade)
        blade.patch_object_store_virtual_hosts.assert_called_once_with(
            names=["tenant1::acme-s3"],
            object_store_virtual_host={"name": "tenant1::Acme-Object"},
        )
        assert _changed(module) is True
        assert sorted(blade.hosts) == ["acme-s3", "tenant1::Acme-Object"]

    @BOTH_MODES
    def test_rename_that_differs_only_in_case_is_not_a_rename(self, check_mode):
        """Names are not case sensitive: the array has no other name to give"""
        module = _module(check_mode=check_mode, name="acme-s3", rename="ACME-S3")
        blade = _blade(_namesakes())
        _run(module, blade)
        _untouched(blade)
        # only the host itself is looked up
        blade.get_object_store_virtual_hosts.assert_called_once_with(names=["acme-s3"])
        assert _changed(module) is False

    @BOTH_MODES
    def test_rename_onto_an_existing_host_refused(self, check_mode):
        """Refused before the hostname and the servers are applied"""
        hosts = _namesakes()
        hosts["acme-object"] = _vhost("acme-object", servers=["tenant_b"])
        module = _module(
            check_mode=check_mode,
            name="acme-s3",
            rename="acme-object",
            hostname="new.acme.com",
            servers=["tenant_a", "tenant_b"],
        )
        blade = _blade(hosts)
        _run(module, blade)
        msg = _failure(module)
        assert "acme-s3 to acme-object" in msg and "already exists" in msg
        _untouched(blade)
        assert _attached(blade, "acme-object") == ["tenant_b"]

    def test_delete_takes_no_notice_of_rename(self):
        """state=absent renames nothing, so a new name is not judged"""
        module = _module(state="absent", name="tenant1::acme-s3", rename="acme-object")
        blade = _blade(_namesakes())
        _run(module, blade)
        blade.delete_object_store_virtual_hosts.assert_called_once_with(
            names=["tenant1::acme-s3"]
        )
        assert _changed(module) is True
        assert sorted(blade.hosts) == ["acme-s3"]

    def test_reserved_host_keeps_its_warning(self):
        """The reserved host is never modified, whatever the new name is"""
        module = _module(name=RESERVED, rename="tenant1::acme-object")
        blade = _blade({RESERVED: _vhost(RESERVED, servers=["*"])})
        _run(module, blade)
        _no_writes(blade)
        module.warn.assert_called_once()
        assert "reserved" in module.warn.call_args[0][0]
        assert _changed(module) is False


def _lookups(blade):
    """The names of the virtual host look-ups in the order they were sent."""
    return [
        call[1]["names"][0]
        for call in blade.get_object_store_virtual_hosts.call_args_list
    ]


class TestBareNewName:
    """A bare new name for a virtual host in a realm stays in that realm"""

    def test_bare_new_name_renames_within_the_realm(self):
        """The array refuses a bare new name, so the realm of name is sent"""
        module = _module(name="tenant1::acme-s3", rename="acme-object")
        blade = _blade(_namesakes())
        _run(module, blade)
        blade.patch_object_store_virtual_hosts.assert_called_once_with(
            names=["tenant1::acme-s3"],
            object_store_virtual_host={"name": "tenant1::acme-object"},
        )
        assert _changed(module) is True
        assert sorted(blade.hosts) == ["acme-s3", "tenant1::acme-object"]
        assert blade.hosts["tenant1::acme-object"].hostname == "a.acme.com"
        assert _attached(blade, "tenant1::acme-object") == ["tenant1::s3srv"]
        # the new name was looked up in the realm, never at array level
        assert _lookups(blade) == ["tenant1::acme-s3", "tenant1::acme-object"]

    def test_bare_new_name_check_mode(self):
        module = _module(check_mode=True, name="tenant1::acme-s3", rename="acme-object")
        blade = _blade(_namesakes())
        _run(module, blade)
        _untouched(blade)
        assert _changed(module) is True
        assert _lookups(blade) == ["tenant1::acme-s3", "tenant1::acme-object"]

    def test_bare_new_name_second_run_is_noop(self):
        """name is gone and the new name exists in the realm: already done"""
        hosts = _namesakes()
        hosts["tenant1::acme-object"] = hosts.pop("tenant1::acme-s3")
        hosts["tenant1::acme-object"].name = "tenant1::acme-object"
        module = _module(name="tenant1::acme-s3", rename="acme-object")
        blade = _blade(hosts)
        _run(module, blade)
        _no_writes(blade)
        assert _changed(module) is False
        assert _lookups(blade) == ["tenant1::acme-s3", "tenant1::acme-object"]

    @BOTH_MODES
    def test_bare_new_name_already_done_manages_the_realm_host(self, check_mode):
        """The host of the new name in the realm is managed, never its
        namesake at array level"""
        module = _module(
            check_mode=check_mode,
            name="tenant1::acme-old",
            rename="acme-s3",
            hostname="new.acme.com",
        )
        blade = _blade(_namesakes())
        _run(module, blade)
        assert _changed(module) is True
        assert _lookups(blade) == ["tenant1::acme-old", "tenant1::acme-s3"]
        assert blade.hosts["acme-s3"].hostname == "b.acme.com"
        assert _attached(blade, "acme-s3") == ["tenant_a"]
        if check_mode:
            _untouched(blade)
        else:
            blade.patch_object_store_virtual_hosts.assert_called_once_with(
                names=["tenant1::acme-s3"],
                object_store_virtual_host={"hostname": "new.acme.com"},
            )
            assert blade.hosts["tenant1::acme-s3"].hostname == "new.acme.com"

    def test_bare_new_name_is_free_although_an_array_level_host_has_it(self):
        """The array-level host of the new name is another virtual host"""
        hosts = _namesakes()
        hosts["acme-object"] = _vhost("acme-object", servers=["tenant_b"])
        module = _module(name="tenant1::acme-s3", rename="acme-object")
        blade = _blade(hosts)
        _run(module, blade)
        blade.patch_object_store_virtual_hosts.assert_called_once_with(
            names=["tenant1::acme-s3"],
            object_store_virtual_host={"name": "tenant1::acme-object"},
        )
        assert _changed(module) is True
        assert sorted(blade.hosts) == [
            "acme-object",
            "acme-s3",
            "tenant1::acme-object",
        ]
        assert _attached(blade, "acme-object") == ["tenant_b"]

    @BOTH_MODES
    def test_bare_new_name_onto_a_host_of_the_realm_refused(self, check_mode):
        """Refused before the hostname and the servers are applied"""
        hosts = _namesakes()
        hosts["tenant1::acme-object"] = _vhost(
            "tenant1::acme-object", servers=["tenant1::s3srv2"]
        )
        module = _module(
            check_mode=check_mode,
            name="tenant1::acme-s3",
            rename="acme-object",
            hostname="new.acme.com",
            servers=["tenant1::s3srv", "tenant1::s3srv2"],
        )
        blade = _blade(hosts)
        _run(module, blade)
        assert _failure(module) == (
            "Cannot rename Object Store Virtual Host tenant1::acme-s3 to "
            "tenant1::acme-object: a virtual host called tenant1::acme-object "
            "already exists."
        )
        _untouched(blade)
        assert _attached(blade, "tenant1::acme-object") == ["tenant1::s3srv2"]

    def test_bare_new_name_with_servers_and_hostname(self):
        """attach, detach, hostname, rename: all on the old name"""
        module = _module(
            name="tenant1::acme-s3",
            rename="acme-object",
            hostname="new.acme.com",
            servers=["tenant1::s3srv2"],
        )
        blade = _blade(_namesakes())
        _run(module, blade)
        calls = blade.patch_object_store_virtual_hosts.call_args_list
        assert all(call[1]["names"] == ["tenant1::acme-s3"] for call in calls)
        assert _bodies(blade) == [
            {"add_attached_servers": [_ref("tenant1::s3srv2")]},
            {"remove_attached_servers": [_ref("tenant1::s3srv")]},
            {"hostname": "new.acme.com"},
            {"name": "tenant1::acme-object"},
        ]
        assert _changed(module) is True
        assert sorted(blade.hosts) == ["acme-s3", "tenant1::acme-object"]
        assert blade.hosts["tenant1::acme-object"].hostname == "new.acme.com"
        assert _attached(blade, "tenant1::acme-object") == ["tenant1::s3srv2"]
        assert blade.hosts["acme-s3"].hostname == "b.acme.com"

    def test_bare_new_name_takes_the_realm_as_the_array_spells_it(self):
        module = _module(name="TENANT1::Acme-S3", rename="Acme-Object")
        blade = _blade(_namesakes())
        _run(module, blade)
        blade.patch_object_store_virtual_hosts.assert_called_once_with(
            names=["tenant1::acme-s3"],
            object_store_virtual_host={"name": "tenant1::Acme-Object"},
        )
        assert _changed(module) is True
        assert sorted(blade.hosts) == ["acme-s3", "tenant1::Acme-Object"]

    def test_bare_new_name_with_white_space_around_the_names(self):
        """The array takes no notice of white space around a name"""
        module = _module(name=" tenant1::acme-s3 ", rename=" acme-object ")
        blade = _blade(_namesakes())
        _run(module, blade)
        blade.patch_object_store_virtual_hosts.assert_called_once_with(
            names=["tenant1::acme-s3"],
            object_store_virtual_host={"name": "tenant1::acme-object"},
        )
        assert _changed(module) is True
        assert _lookups(blade) == [" tenant1::acme-s3 ", "tenant1::acme-object"]

    @BOTH_MODES
    @pytest.mark.parametrize("rename", ["acme-s3", "ACME-S3", " Acme-S3 "])
    def test_bare_new_name_that_is_the_name_of_the_host_is_not_a_rename(
        self, check_mode, rename
    ):
        """Names are not case sensitive: the array has no other name to give"""
        module = _module(check_mode=check_mode, name="tenant1::acme-s3", rename=rename)
        blade = _blade(_namesakes())
        _run(module, blade)
        _untouched(blade)
        # only the host itself is looked up
        assert _lookups(blade) == ["tenant1::acme-s3"]
        assert _changed(module) is False

    @BOTH_MODES
    def test_bare_new_name_with_neither_name_creates_the_host(self, check_mode):
        """Neither name exists in the realm: the host is created with the new
        name in the realm"""
        module = _module(
            check_mode=check_mode,
            name="tenant1::new",
            rename="acme-object",
            hostname="new.acme.com",
            servers=["tenant1::s3srv"],
        )
        blade = _blade(_namesakes())
        _run(module, blade)
        assert _changed(module) is True
        assert _lookups(blade)[:2] == ["tenant1::new", "tenant1::acme-object"]
        blade.patch_object_store_virtual_hosts.assert_not_called()
        if check_mode:
            blade.post_object_store_virtual_hosts.assert_not_called()
        else:
            blade.post_object_store_virtual_hosts.assert_called_once_with(
                names=["tenant1::acme-object"],
                object_store_virtual_host={
                    "hostname": "new.acme.com",
                    "attached_servers": [_ref("tenant1::s3srv")],
                },
            )
            assert "tenant1::new" not in blade.hosts
            assert _attached(blade, "tenant1::acme-object") == ["tenant1::s3srv"]

    @BOTH_MODES
    def test_blank_new_name_is_not_completed_with_the_realm(self, check_mode):
        module = _module(check_mode=check_mode, name="tenant1::acme-s3", rename=" ")
        blade = _blade(_namesakes())
        _run(module, blade)
        assert "cannot move a virtual host into or out of a realm" in _failure(module)
        blade.get_object_store_virtual_hosts.assert_not_called()
        _untouched(blade)

    @BOTH_MODES
    def test_pattern_as_bare_new_name_refused(self, check_mode):
        module = _module(check_mode=check_mode, name="tenant1::acme-old", rename="*")
        blade = _blade(_namesakes())
        _run(module, blade)
        assert _failure(module).startswith(
            "rename must be the name of one Object Store Virtual Host: in * "
        )
        blade.get_object_store_virtual_hosts.assert_not_called()
        _untouched(blade)

    @BOTH_MODES
    def test_bare_new_name_and_a_server_outside_the_realm_refused(self, check_mode):
        """The server rule holds whatever the form of the new name"""
        module = _module(
            check_mode=check_mode,
            name="tenant1::acme-s3",
            rename="acme-object",
            servers=["tenant1::s3srv", "tenant_a"],
        )
        blade = _blade(_namesakes())
        _run(module, blade)
        msg = _failure(module)
        assert "Server tenant_a cannot be attached" in msg
        assert "servers of that realm, named tenant1::<server>" in msg
        blade.get_object_store_virtual_hosts.assert_not_called()
        _untouched(blade)

    def test_refused_lookup_of_the_bare_new_name_is_reported(self):
        """Whether the new name is free in the realm must be known first"""
        module = _module(
            name="tenant1::acme-s3", rename="acme-object", hostname="new.acme.com"
        )
        blade = _blade(_namesakes())
        inner = blade.get_object_store_virtual_hosts.side_effect

        def _get(**kwargs):
            if kwargs.get("names") == ["tenant1::acme-object"]:
                return _response(403, error="Operation not permitted.")
            return inner(**kwargs)

        blade.get_object_store_virtual_hosts.side_effect = _get
        _run(module, blade)
        assert _failure(module) == (
            "Failed to read Object Store Virtual Host tenant1::acme-object. "
            "Error: Operation not permitted."
        )
        _untouched(blade)

    def test_delete_takes_no_notice_of_a_bare_new_name(self):
        """state=absent renames nothing: the new name is not looked up"""
        hosts = _namesakes()
        hosts["tenant1::acme-object"] = _vhost(
            "tenant1::acme-object", servers=["tenant1::s3srv2"]
        )
        module = _module(state="absent", name="tenant1::gone", rename="acme-object")
        blade = _blade(hosts)
        _run(module, blade)
        _no_writes(blade)
        assert _lookups(blade) == ["tenant1::gone"]
        assert _changed(module) is False
        assert "tenant1::acme-object" in blade.hosts

    def test_array_level_new_name_is_never_completed(self):
        """An array-scoped host keeps its bare new name"""
        module = _module(name="acme-s3", rename="acme-object")
        blade = _blade(_namesakes())
        _run(module, blade)
        blade.patch_object_store_virtual_hosts.assert_called_once_with(
            names=["acme-s3"], object_store_virtual_host={"name": "acme-object"}
        )
        assert _changed(module) is True
        assert _lookups(blade) == ["acme-s3", "acme-object"]
        assert sorted(blade.hosts) == ["acme-object", "tenant1::acme-s3"]

    # ---------------- the attached-server guard holds for a bare new name

    @BOTH_MODES
    def test_bare_new_name_with_empty_servers_refused(self, check_mode):
        module = _module(
            check_mode=check_mode,
            name="tenant1::acme-s3",
            rename="acme-object",
            servers=[],
        )
        blade = _blade(_namesakes())
        _run(module, blade)
        msg = _failure(module)
        assert "servers cannot be an empty list" in msg
        assert "must stay attached to at least one object store server" in msg
        _untouched(blade)

    @BOTH_MODES
    def test_bare_new_name_already_done_with_empty_servers_refused(self, check_mode):
        """name is gone, the new name exists: the renamed host is guarded"""
        module = _module(
            check_mode=check_mode,
            name="tenant1::acme-old",
            rename="acme-s3",
            servers=[],
        )
        blade = _blade(_namesakes())
        _run(module, blade)
        assert "servers cannot be an empty list" in _failure(module)
        _untouched(blade)

    @BOTH_MODES
    def test_bare_new_name_for_a_host_without_a_server_refused(self, check_mode):
        """A host with no attached server is not renamed until one is attached"""
        hosts = _namesakes()
        hosts["tenant1::acme-s3"].attached_servers = []
        module = _module(
            check_mode=check_mode, name="tenant1::acme-s3", rename="acme-object"
        )
        blade = _blade(hosts)
        _run(module, blade)
        msg = _failure(module)
        assert "has no attached server and is not modified" in msg
        _no_writes(blade)
        assert sorted(blade.hosts) == ["acme-s3", "tenant1::acme-s3"]

    def test_bare_new_name_attaches_a_server_before_the_rename(self):
        """A host with no attached server gets its server first"""
        hosts = _namesakes()
        hosts["tenant1::acme-s3"].attached_servers = []
        module = _module(
            name="tenant1::acme-s3", rename="acme-object", servers=["tenant1::s3srv"]
        )
        blade = _blade(hosts)
        _run(module, blade)
        assert _bodies(blade) == [
            {"add_attached_servers": [_ref("tenant1::s3srv")]},
            {"name": "tenant1::acme-object"},
        ]
        assert _changed(module) is True
        assert _attached(blade, "tenant1::acme-object") == ["tenant1::s3srv"]

    @BOTH_MODES
    def test_bare_new_name_keeps_the_attached_server(self, check_mode):
        """servers names the attached server: the rename is the only request"""
        module = _module(
            check_mode=check_mode,
            name="tenant1::acme-s3",
            rename="acme-object",
            servers=["tenant1::s3srv"],
        )
        blade = _blade(_namesakes())
        _run(module, blade)
        assert _changed(module) is True
        if check_mode:
            _untouched(blade)
        else:
            assert _bodies(blade) == [{"name": "tenant1::acme-object"}]
            assert _attached(blade, "tenant1::acme-object") == ["tenant1::s3srv"]

    def test_bare_new_name_create_without_a_default_server_refused(self):
        """Neither name exists and the realm has no default server: no create"""
        module = _module(
            name="tenant1::new", rename="acme-object", hostname="new.acme.com"
        )
        blade = _blade(_namesakes(), realm_defaults={"tenant1": None})
        _run(module, blade)
        msg = _failure(module)
        assert "has no default object store server" in msg
        _no_writes(blade)

    # ---------------- every form of the new name, in any letter case

    @pytest.mark.parametrize(
        "name,rename,old,new",
        [
            (
                "tenant1::acme-s3",
                "acme-object",
                "tenant1::acme-s3",
                "tenant1::acme-object",
            ),
            (
                "TENANT1::ACME-S3",
                "Acme-Object",
                "tenant1::acme-s3",
                "tenant1::Acme-Object",
            ),
            (
                "tenant1::acme-s3",
                "TENANT1::Acme-Object",
                "tenant1::acme-s3",
                "tenant1::Acme-Object",
            ),
            ("acme-s3", "acme-object", "acme-s3", "acme-object"),
        ],
    )
    def test_rename_request_holds_the_name_alone_and_is_not_repeated(
        self, name, rename, old, new
    ):
        """Whatever the form of the new name, the rename sends no list of
        servers, the host keeps the servers it had, and a second run finds
        the host under its new name with nothing left to do"""
        hosts = _namesakes()
        hosts[old].attached_servers = _server_refs(
            ["tenant1::s3srv", "tenant1::s3srv2"]
            if "::" in old
            else ["tenant_a", "tenant_b"]
        )
        servers = _attached(_blade(hosts), old)
        module = _module(name=name, rename=rename)
        blade = _blade(hosts)
        _run(module, blade)
        blade.patch_object_store_virtual_hosts.assert_called_once_with(
            names=[old], object_store_virtual_host={"name": new}
        )
        assert _changed(module) is True
        assert old not in blade.hosts
        assert _attached(blade, new) == servers
        for check_mode in (False, True):
            module = _module(check_mode=check_mode, name=name, rename=rename)
            again = _blade(blade.hosts)
            _run(module, again)
            _no_writes(again)
            assert _changed(module) is False
            assert _attached(again, new) == servers

    @BOTH_MODES
    @pytest.mark.parametrize(
        "name,rename",
        [("tenant1::acme-s3", "ACME-OBJECT"), ("TENANT1::ACME-S3", "acme-object")],
    )
    def test_bare_new_name_in_another_case_onto_a_host_of_the_realm_refused(
        self, check_mode, name, rename
    ):
        """The other host of the realm has the new name in any letter case"""
        hosts = _namesakes()
        hosts["tenant1::acme-object"] = _vhost(
            "tenant1::acme-object", servers=["tenant1::s3srv2"]
        )
        module = _module(
            check_mode=check_mode,
            name=name,
            rename=rename,
            hostname="new.acme.com",
            servers=["tenant1::s3srv2"],
        )
        blade = _blade(hosts)
        _run(module, blade)
        assert "already exists" in _failure(module)
        _untouched(blade)
        assert _attached(blade, "tenant1::acme-object") == ["tenant1::s3srv2"]

    @BOTH_MODES
    @pytest.mark.parametrize(
        "name,rename",
        [("tenant1::acme-old", "ACME-S3"), ("TENANT1::ACME-OLD", "acme-s3")],
    )
    def test_bare_new_name_already_done_in_another_case(self, check_mode, name, rename):
        """name is gone and the realm has the new name in another letter case:
        nothing to do, and the host found is guarded like any other"""
        module = _module(check_mode=check_mode, name=name, rename=rename)
        blade = _blade(_namesakes())
        _run(module, blade)
        _untouched(blade)
        assert _changed(module) is False
        module = _module(check_mode=check_mode, name=name, rename=rename, servers=[])
        blade = _blade(_namesakes())
        _run(module, blade)
        assert "servers cannot be an empty list" in _failure(module)
        _untouched(blade)


class TestServerScope:
    """A virtual host is only attached to servers of its own scope"""

    @BOTH_MODES
    def test_realm_host_refuses_an_array_level_server(self, check_mode):
        """Refused whole: the array would refuse the attach after other changes"""
        module = _module(
            check_mode=check_mode,
            name="tenant1::acme-s3",
            hostname="new.acme.com",
            servers=["tenant1::s3srv", "tenant_a"],
        )
        blade = _blade(_namesakes())
        _run(module, blade)
        msg = _failure(module)
        assert "Server tenant_a cannot be attached" in msg
        assert "servers of that realm, named tenant1::<server>" in msg
        blade.get_object_store_virtual_hosts.assert_not_called()
        _untouched(blade)

    @BOTH_MODES
    def test_realm_host_refuses_a_server_of_another_realm(self, check_mode):
        module = _module(
            check_mode=check_mode,
            name="tenant1::acme-s3",
            servers=["tenant1::s3srv", "tenant2::s3srv"],
        )
        blade = _blade(_namesakes())
        _run(module, blade)
        assert "Server tenant2::s3srv cannot be attached" in _failure(module)
        _untouched(blade)

    @BOTH_MODES
    def test_array_host_refuses_a_realm_server(self, check_mode):
        module = _module(
            check_mode=check_mode,
            name="acme-s3",
            servers=["tenant_a", "tenant1::s3srv"],
        )
        blade = _blade(_namesakes())
        _run(module, blade)
        msg = _failure(module)
        assert "Server tenant1::s3srv cannot be attached" in msg
        assert "outside of any realm" in msg
        _untouched(blade)

    @BOTH_MODES
    def test_create_in_a_realm_refuses_an_array_level_server(self, check_mode):
        """tenant_a exists, so only the scope check stops this create"""
        module = _module(
            check_mode=check_mode,
            name="tenant1::new",
            hostname="new.acme.com",
            servers=["tenant_a"],
        )
        blade = _blade()
        _run(module, blade)
        assert "Server tenant_a cannot be attached" in _failure(module)
        blade.get_servers.assert_not_called()
        _no_writes(blade)

    @BOTH_MODES
    def test_create_at_array_level_refuses_a_realm_server(self, check_mode):
        module = _module(
            check_mode=check_mode, name="new-s3", servers=["tenant1::s3srv"]
        )
        blade = _blade()
        _run(module, blade)
        assert "outside of any realm" in _failure(module)
        blade.get_servers.assert_not_called()
        _no_writes(blade)

    def test_server_realm_in_another_case_is_the_same_realm(self):
        module = _module(name="tenant1::acme-s3", servers=["TENANT1::S3SRV"])
        blade = _blade(_namesakes())
        _run(module, blade)
        _untouched(blade)
        assert _changed(module) is False

    def test_attach_with_the_realm_in_another_case(self):
        module = _module(
            name="tenant1::acme-s3", servers=["tenant1::s3srv", "TENANT1::s3srv2"]
        )
        blade = _blade(_namesakes())
        _run(module, blade)
        assert _bodies(blade) == [{"add_attached_servers": [_ref("TENANT1::s3srv2")]}]
        assert _changed(module) is True

    def test_wildcard_is_left_to_the_array_for_a_realm_host(self):
        module = _module(name="tenant1::new", hostname="new.acme.com", servers=["*"])
        blade = _blade()
        _run(module, blade)
        blade.post_object_store_virtual_hosts.assert_called_once_with(
            names=["tenant1::new"],
            object_store_virtual_host={
                "hostname": "new.acme.com",
                "attached_servers": [_ref("*")],
            },
        )
        assert _changed(module) is True

    def test_blank_server_name_keeps_its_own_message(self):
        module = _module(name="tenant1::acme-s3", servers=["tenant1::s3srv", " "])
        blade = _blade(_namesakes())
        _run(module, blade)
        assert "empty server name" in _failure(module)
        _untouched(blade)

    def test_delete_takes_no_notice_of_servers(self):
        module = _module(state="absent", name="tenant1::acme-s3", servers=["tenant_a"])
        blade = _blade(_namesakes())
        _run(module, blade)
        blade.delete_object_store_virtual_hosts.assert_called_once_with(
            names=["tenant1::acme-s3"]
        )
        assert _changed(module) is True

    def test_reserved_host_keeps_its_warning(self):
        module = _module(name=RESERVED, servers=["tenant1::s3srv"])
        blade = _blade({RESERVED: _vhost(RESERVED, servers=["*"])})
        _run(module, blade)
        _no_writes(blade)
        module.warn.assert_called_once()
        assert "reserved" in module.warn.call_args[0][0]
        assert _changed(module) is False

    # ---------------- hostname of a realm host ----------------

    @BOTH_MODES
    def test_create_in_a_realm_without_hostname_refused(self, check_mode):
        """The array requires a hostname for a virtual host in a realm"""
        module = _module(
            check_mode=check_mode, name="tenant1::new", servers=["tenant1::s3srv"]
        )
        blade = _blade()
        _run(module, blade)
        msg = _failure(module)
        assert "tenant1::new was not created" in msg and "requires hostname" in msg
        _no_writes(blade)

    def test_create_at_array_level_needs_no_hostname(self):
        module = _module(name="new-s3", servers=["tenant_a"])
        blade = _blade()
        _run(module, blade)
        blade.post_object_store_virtual_hosts.assert_called_once_with(
            names=["new-s3"],
            object_store_virtual_host={"attached_servers": [_ref("tenant_a")]},
        )
        assert _changed(module) is True

    def test_existing_realm_host_needs_no_hostname(self):
        module = _module(name="tenant1::acme-s3", servers=["tenant1::s3srv"])
        blade = _blade(_namesakes())
        _run(module, blade)
        _untouched(blade)
        assert _changed(module) is False


class TestCheckedReads:
    """A read the array refuses is reported, never taken for an absent host"""

    REFUSAL = "Operation not permitted."

    def _refusing(self, blade, names=None):
        """Make the look-up of names (every look-up when None) answer 403."""
        inner = blade.get_object_store_virtual_hosts.side_effect

        def _get(**kwargs):
            if names is None or kwargs.get("names") == names:
                return _response(403, error=self.REFUSAL)
            return inner(**kwargs)

        blade.get_object_store_virtual_hosts.side_effect = _get

    @BOTH_MODES
    def test_refused_lookup_is_not_a_reason_to_create(self, check_mode):
        module = _module(check_mode=check_mode, hostname="s3.acme.com")
        blade = _blade({"acme-s3": _vhost("acme-s3")})
        self._refusing(blade)
        _run(module, blade)
        assert _failure(module) == (
            "Failed to read Object Store Virtual Host acme-s3. "
            "Error: Operation not permitted."
        )
        _no_writes(blade)

    def test_refused_lookup_is_not_read_as_absent_on_delete(self):
        module = _module(state="absent")
        blade = _blade({"acme-s3": _vhost("acme-s3")})
        self._refusing(blade)
        _run(module, blade)
        assert "Failed to read" in _failure(module)
        assert self.REFUSAL in _failure(module)
        _no_writes(blade)
        assert "acme-s3" in blade.hosts

    @BOTH_MODES
    def test_refused_lookup_of_the_new_name_is_reported(self, check_mode):
        """Whether the new name is free must be known before anything is sent"""
        module = _module(
            check_mode=check_mode, rename="acme-object", hostname="s3.acme.com"
        )
        blade = _blade({"acme-s3": _vhost("acme-s3", hostname="acme-s3")})
        self._refusing(blade, names=["acme-object"])
        _run(module, blade)
        assert _failure(module) == (
            "Failed to read Object Store Virtual Host acme-object. "
            "Error: Operation not permitted."
        )
        _no_writes(blade)
        assert blade.hosts["acme-s3"].hostname == "acme-s3"

    def test_missing_host_is_absent(self):
        """Only the array's 'does not exist' answer reads as absent"""
        blade = _blade()
        module = _module()
        with patch(MOD + ".get_error_message", side_effect=_error_of):
            assert _find_host(module, blade, "acme-s3", {}) is None
        module.fail_json.assert_not_called()

    def test_empty_answer_is_absent(self):
        blade = Mock()
        blade.get_object_store_virtual_hosts.return_value = _response(200, items=[])
        module = _module()
        ctx = {"context_names": ["peer1"]}
        assert _find_host(module, blade, "acme-s3", ctx) is None
        blade.get_object_store_virtual_hosts.assert_called_once_with(
            names=["acme-s3"], context_names=["peer1"]
        )
        module.fail_json.assert_not_called()

    def test_found_host_is_returned(self):
        vhost = _vhost("acme-s3")
        blade = _blade({"acme-s3": vhost})
        assert _find_host(_module(), blade, "ACME-S3", {}) is vhost

    def test_fleet_context_read_that_fails_is_reported(self):
        """The array is in a fleet but its own name cannot be read"""
        module = _module()
        blade = _blade()
        blade.get_fleets.return_value = _response(200, items=[Mock()])
        blade.get_arrays.return_value = _response(403, error=self.REFUSAL)
        _run(module, blade)
        msg = _failure(module)
        assert "fleet context" in msg and msg.endswith("Error: " + self.REFUSAL)
        blade.get_object_store_virtual_hosts.assert_not_called()
        _no_writes(blade)


class TestStoredName:
    """A host is found in any letter case and written under its stored name"""

    def test_host_is_changed_under_the_name_the_array_stores(self):
        module = _module(
            name="TENANT1::ACME-S3",
            hostname="new.acme.com",
            servers=["tenant1::s3srv2"],
            rename="tenant1::acme-object",
        )
        blade = _blade(_namesakes())
        _run(module, blade)
        calls = blade.patch_object_store_virtual_hosts.call_args_list
        assert len(calls) == 4
        assert all(call[1]["names"] == ["tenant1::acme-s3"] for call in calls)
        assert _changed(module) is True
        assert blade.hosts["tenant1::acme-object"].hostname == "new.acme.com"
        assert _attached(blade, "tenant1::acme-object") == ["tenant1::s3srv2"]

    def test_host_is_deleted_under_the_name_the_array_stores(self):
        module = _module(state="absent", name="Acme-S3")
        blade = _blade(_namesakes())
        _run(module, blade)
        blade.delete_object_store_virtual_hosts.assert_called_once_with(
            names=["acme-s3"]
        )
        assert _changed(module) is True
        assert sorted(blade.hosts) == ["tenant1::acme-s3"]

    def test_renamed_host_is_changed_under_the_name_the_array_stores(self):
        """Second run of a rename: the new name is given in another case"""
        module = _module(
            name="tenant1::acme-old", rename="Tenant1::Acme-S3", hostname="new.acme.com"
        )
        blade = _blade(_namesakes())
        _run(module, blade)
        blade.patch_object_store_virtual_hosts.assert_called_once_with(
            names=["tenant1::acme-s3"],
            object_store_virtual_host={"hostname": "new.acme.com"},
        )
        assert _changed(module) is True

    @BOTH_MODES
    def test_reserved_host_in_another_case_is_still_reserved(self, check_mode):
        module = _module(
            check_mode=check_mode, name="S3.AmazonAWS.com", hostname="s3.acme.com"
        )
        blade = _blade({RESERVED: _vhost(RESERVED, servers=["*"])})
        _run(module, blade)
        _no_writes(blade)
        module.warn.assert_called_once()
        assert "reserved" in module.warn.call_args[0][0]
        assert _changed(module) is False

    def test_reserved_host_in_another_case_is_not_deleted(self):
        module = _module(state="absent", name="S3.AMAZONAWS.COM")
        blade = _blade({RESERVED: _vhost(RESERVED, servers=["*"])})
        _run(module, blade)
        _no_writes(blade)
        module.warn.assert_called_once()
        assert _changed(module) is False


class TestOneName:
    """Only the virtual host that has the name given is ever read as found"""

    @BOTH_MODES
    def test_pattern_as_name_refused(self, check_mode):
        """The array would answer with every host the pattern matches"""
        module = _module(check_mode=check_mode, name="acme-*", hostname="new.acme.com")
        blade = _blade(_namesakes())
        _run(module, blade)
        assert _failure(module) == (
            "name must be the name of one Object Store Virtual Host: in acme-* "
            "the array reads * as a pattern and a comma as a separator of names."
        )
        blade.get_object_store_virtual_hosts.assert_not_called()
        _untouched(blade)

    @BOTH_MODES
    def test_pattern_as_name_deletes_nothing(self, check_mode):
        """No host has such a name, so there is nothing to delete"""
        module = _module(check_mode=check_mode, state="absent", name="*")
        blade = _blade(_namesakes())
        _run(module, blade)
        assert _changed(module) is False
        module.fail_json.assert_not_called()
        module.warn.assert_called_once()
        assert blade.mock_calls == []
        assert sorted(blade.hosts) == ["acme-s3", "tenant1::acme-s3"]

    @BOTH_MODES
    def test_pattern_as_realm_of_the_name_refused(self, check_mode):
        """*::host would find the host of that name in any realm"""
        module = _module(
            check_mode=check_mode, name="*::acme-s3", hostname="new.acme.com"
        )
        blade = _blade(_namesakes())
        _run(module, blade)
        assert "name must be the name of one" in _failure(module)
        _untouched(blade)

    @BOTH_MODES
    def test_list_of_names_refused(self, check_mode):
        """Both exist: the array would answer with both"""
        module = _module(check_mode=check_mode, name="acme-s3,tenant1::acme-s3")
        blade = _blade(_namesakes())
        _run(module, blade)
        assert "name must be the name of one" in _failure(module)
        blade.get_object_store_virtual_hosts.assert_not_called()
        _untouched(blade)
        assert sorted(blade.hosts) == ["acme-s3", "tenant1::acme-s3"]

    @BOTH_MODES
    def test_list_of_names_deletes_nothing(self, check_mode):
        """Both exist, but a delete is for the one host of that name"""
        module = _module(
            check_mode=check_mode, state="absent", name="acme-s3,tenant1::acme-s3"
        )
        blade = _blade(_namesakes())
        _run(module, blade)
        assert _changed(module) is False
        module.fail_json.assert_not_called()
        module.warn.assert_called_once()
        assert blade.mock_calls == []
        assert sorted(blade.hosts) == ["acme-s3", "tenant1::acme-s3"]

    @BOTH_MODES
    def test_pattern_as_new_name_refused(self, check_mode):
        """name is absent: a pattern must not find a host to manage instead"""
        module = _module(
            check_mode=check_mode,
            name="acme-old",
            rename="acme-*",
            hostname="new.acme.com",
        )
        blade = _blade(_namesakes())
        _run(module, blade)
        assert _failure(module).startswith(
            "rename must be the name of one Object Store Virtual Host: in acme-* "
        )
        blade.get_object_store_virtual_hosts.assert_not_called()
        _untouched(blade)

    @BOTH_MODES
    def test_list_as_new_name_refused(self, check_mode):
        module = _module(check_mode=check_mode, name="acme-s3", rename="acme-a,acme-b")
        blade = _blade(_namesakes())
        _run(module, blade)
        assert "rename must be the name of one" in _failure(module)
        _untouched(blade)

    def test_delete_takes_no_notice_of_a_pattern_as_new_name(self):
        module = _module(state="absent", name="acme-s3", rename="acme-*")
        blade = _blade(_namesakes())
        _run(module, blade)
        blade.delete_object_store_virtual_hosts.assert_called_once_with(
            names=["acme-s3"]
        )
        assert _changed(module) is True

    def test_name_with_white_space_around_it_is_the_stored_host(self):
        """The array finds it, so it is written under its stored name"""
        module = _module(name=" Acme-S3 ", hostname="new.acme.com")
        blade = _blade(_namesakes())
        _run(module, blade)
        blade.patch_object_store_virtual_hosts.assert_called_once_with(
            names=["acme-s3"],
            object_store_virtual_host={"hostname": "new.acme.com"},
        )
        assert _changed(module) is True
        assert blade.hosts["tenant1::acme-s3"].hostname == "a.acme.com"

    def test_new_name_with_white_space_that_differs_only_in_case(self):
        module = _module(name="acme-s3", rename=" ACME-S3 ")
        blade = _blade(_namesakes())
        _run(module, blade)
        _untouched(blade)
        assert _changed(module) is False

    @BOTH_MODES
    def test_answer_with_another_host_is_not_taken(self, check_mode):
        """Whatever makes the array answer with a host of another name"""
        module = _module(check_mode=check_mode, hostname="new.acme.com")
        blade = _blade(_namesakes())
        other = blade.hosts["tenant1::acme-s3"]
        blade.get_object_store_virtual_hosts.side_effect = None
        blade.get_object_store_virtual_hosts.return_value = _response(
            200, items=[other]
        )
        _run(module, blade)
        assert _failure(module) == (
            "Failed to read Object Store Virtual Host acme-s3: the array "
            "answered with tenant1::acme-s3, which does not have that name. "
            "Give the name of one virtual host."
        )
        _untouched(blade)

    def test_answer_with_another_host_is_not_deleted(self):
        module = _module(state="absent")
        blade = _blade(_namesakes())
        other = blade.hosts["tenant1::acme-s3"]
        blade.get_object_store_virtual_hosts.side_effect = None
        blade.get_object_store_virtual_hosts.return_value = _response(
            200, items=[other]
        )
        _run(module, blade)
        assert "which does not have that name" in _failure(module)
        _untouched(blade)
        assert sorted(blade.hosts) == ["acme-s3", "tenant1::acme-s3"]

    @BOTH_MODES
    def test_answer_with_another_host_is_not_adopted_as_renamed(self, check_mode):
        """name is absent and the look-up of the new name returns another host"""
        module = _module(
            check_mode=check_mode,
            name="acme-old",
            rename="acme-new",
            hostname="new.acme.com",
        )
        blade = _blade(_namesakes())
        other = blade.hosts["acme-s3"]
        inner = blade.get_object_store_virtual_hosts.side_effect

        def _get(**kwargs):
            if kwargs.get("names") == ["acme-new"]:
                return _response(200, items=[other])
            return inner(**kwargs)

        blade.get_object_store_virtual_hosts.side_effect = _get
        _run(module, blade)
        msg = _failure(module)
        assert "Failed to read Object Store Virtual Host acme-new" in msg
        assert "answered with acme-s3" in msg
        _untouched(blade)

    def test_host_is_picked_by_name_from_a_longer_answer(self):
        vhost = _vhost("acme-s3")
        other = _vhost("acme-s33")
        blade = Mock()
        blade.get_object_store_virtual_hosts.return_value = _response(
            200, items=[other, vhost]
        )
        module = _module()
        assert _find_host(module, blade, "ACME-S3", {}) is vhost
        assert _get_host(blade, " acme-s3", {}) is vhost
        module.fail_json.assert_not_called()

    def test_read_back_does_not_take_another_host(self):
        blade = Mock()
        blade.get_object_store_virtual_hosts.return_value = _response(
            200, items=[_vhost("acme-s33")]
        )
        assert _get_host(blade, "acme-s3", {}) is None

    def test_created_host_is_not_confirmed_by_another_host(self):
        """The read-back after a create looks for the new host by its name"""
        module = _module(name="acme-new", servers=["tenant_a"])
        blade = _blade(_namesakes())
        other = blade.hosts["acme-s3"]
        inner = blade.get_object_store_virtual_hosts.side_effect
        calls = []

        def _get(**kwargs):
            calls.append(kwargs.get("names"))
            if len(calls) > 1:
                return _response(200, items=[other])
            return inner(**kwargs)

        blade.get_object_store_virtual_hosts.side_effect = _get
        _run(module, blade)
        assert "an attached server could not be confirmed" in _failure(module)
        blade.delete_object_store_virtual_hosts.assert_called_once_with(
            names=["acme-new"]
        )
        assert sorted(blade.hosts) == ["acme-s3", "tenant1::acme-s3"]

    def test_reserved_host_in_another_case_keeps_its_warning_for_any_new_name(self):
        """A new name in a realm is not judged for the reserved host"""
        module = _module(name="S3.AmazonAWS.com", rename="tenant1::acme-object")
        blade = _blade({RESERVED: _vhost(RESERVED, servers=["*"])})
        _run(module, blade)
        _no_writes(blade)
        module.warn.assert_called_once()
        assert "reserved" in module.warn.call_args[0][0]
        assert _changed(module) is False

    def test_name_with_white_space_around_its_realm_is_in_that_realm(self):
        module = _module(
            name=" tenant1::acme-s3",
            servers=["tenant1::s3srv", "tenant1::s3srv2"],
        )
        blade = _blade(_namesakes())
        _run(module, blade)
        assert _bodies(blade) == [{"add_attached_servers": [_ref("tenant1::s3srv2")]}]
        assert _changed(module) is True


class TestServersByName:
    """A new virtual host only names servers the array has under that name"""

    @BOTH_MODES
    def test_two_servers_in_one_entry_refused(self, check_mode):
        """The array answers that look-up with both servers; none has the name"""
        module = _module(
            check_mode=check_mode, name="new-s3", servers=["tenant_a,tenant_b"]
        )
        blade = _blade()
        _run(module, blade)
        assert _failure(module) == (
            "Object Store Virtual Host new-s3 was not created: servers "
            "tenant_a,tenant_b could not all be found."
        )
        blade.get_servers.assert_called_once_with(names=["tenant_a,tenant_b"])
        _no_writes(blade)

    @BOTH_MODES
    def test_one_server_twice_in_one_entry_refused(self, check_mode):
        module = _module(
            check_mode=check_mode, name="new-s3", servers=["tenant_a,tenant_a"]
        )
        blade = _blade()
        _run(module, blade)
        assert "could not all be found" in _failure(module)
        _no_writes(blade)

    def test_server_in_another_case_is_found_by_name(self):
        module = _module(name="new-s3", servers=["Tenant_A", "TENANT_B"])
        blade = _blade()
        _run(module, blade)
        blade.post_object_store_virtual_hosts.assert_called_once_with(
            names=["new-s3"],
            object_store_virtual_host={
                "attached_servers": [_ref("Tenant_A"), _ref("TENANT_B")]
            },
        )
        assert _changed(module) is True

    def test_one_missing_server_of_two_refused(self):
        module = _module(name="new-s3", servers=["tenant_a", "nosuch"])
        blade = _blade()
        _run(module, blade)
        assert "was not created" in _failure(module)
        _no_writes(blade)


class TestRenameOfNoHost:
    """A rename task where neither name exists creates the new name"""

    @BOTH_MODES
    def test_host_is_created_with_the_new_name_in_one_request(self, check_mode):
        module = _module(
            check_mode=check_mode,
            name="acme-old",
            rename="acme-object",
            servers=["tenant_a"],
        )
        blade = _blade(_namesakes())
        _run(module, blade)
        assert _changed(module) is True
        assert _lookups(blade)[:2] == ["acme-old", "acme-object"]
        blade.patch_object_store_virtual_hosts.assert_not_called()
        blade.delete_object_store_virtual_hosts.assert_not_called()
        if check_mode:
            _untouched(blade)
            assert sorted(blade.hosts) == ["acme-s3", "tenant1::acme-s3"]
        else:
            blade.post_object_store_virtual_hosts.assert_called_once_with(
                names=["acme-object"],
                object_store_virtual_host={
                    "attached_servers": [_ref("tenant_a")],
                    "hostname": "acme-old",
                },
            )
            assert "acme-old" not in blade.hosts
            assert blade.hosts["acme-object"].hostname == "acme-old"
            assert _attached(blade, "acme-object") == ["tenant_a"]

    @BOTH_MODES
    def test_second_run_finds_the_new_name_and_changes_nothing(self, check_mode):
        task = dict(name="acme-old", rename="acme-object", servers=["tenant_a"])
        blade = _blade()
        _run(_module(**task), blade)
        module = _module(check_mode=check_mode, **task)
        again = _blade(blade.hosts)
        _run(module, again)
        _no_writes(again)
        assert _changed(module) is False
        assert sorted(again.hosts) == ["acme-object"]
        assert again.hosts["acme-object"].hostname == "acme-old"

    def test_hostname_of_the_task_is_the_hostname_of_the_new_host(self):
        module = _module(
            name="acme-old",
            rename="acme-object",
            hostname="s3.acme.com",
            servers=["tenant_a", "tenant_b"],
        )
        blade = _blade()
        _run(module, blade)
        blade.post_object_store_virtual_hosts.assert_called_once_with(
            names=["acme-object"],
            object_store_virtual_host={
                "attached_servers": [_ref("tenant_a"), _ref("tenant_b")],
                "hostname": "s3.acme.com",
            },
        )
        assert _changed(module) is True
        assert sorted(blade.hosts) == ["acme-object"]

    def test_hostname_is_the_old_name_without_white_space(self):
        module = _module(name=" acme-old ", rename="acme-object")
        blade = _blade()
        _run(module, blade)
        blade.post_object_store_virtual_hosts.assert_called_once_with(
            names=["acme-object"],
            object_store_virtual_host={
                "attached_servers": [_ref(DEFAULT_SERVER)],
                "hostname": "acme-old",
            },
        )
        assert _changed(module) is True

    @BOTH_MODES
    @pytest.mark.parametrize("rename", ["tenant1::acme-object", "acme-object"])
    def test_host_in_a_realm_is_created_with_the_new_name(self, check_mode, rename):
        """The hostname of a host in a realm always comes from the task"""
        module = _module(
            check_mode=check_mode,
            name="tenant1::acme-old",
            rename=rename,
            hostname="new.acme.com",
        )
        blade = _blade(_namesakes(), realm_defaults={"tenant1": "tenant1::s3srv2"})
        _run(module, blade)
        assert _changed(module) is True
        assert _lookups(blade)[:2] == ["tenant1::acme-old", "tenant1::acme-object"]
        blade.patch_object_store_virtual_hosts.assert_not_called()
        if check_mode:
            _untouched(blade)
        else:
            blade.post_object_store_virtual_hosts.assert_called_once_with(
                names=["tenant1::acme-object"],
                object_store_virtual_host={
                    "attached_servers": [_ref("tenant1::s3srv2")],
                    "hostname": "new.acme.com",
                },
            )
            assert "tenant1::acme-old" not in blade.hosts
            assert _attached(blade, "tenant1::acme-object") == ["tenant1::s3srv2"]

    @BOTH_MODES
    def test_host_in_a_realm_without_hostname_refused(self, check_mode):
        """The old name is never the hostname of a host in a realm"""
        module = _module(
            check_mode=check_mode,
            name="tenant1::acme-old",
            rename="acme-object",
            servers=["tenant1::s3srv"],
        )
        blade = _blade(_namesakes())
        _run(module, blade)
        assert _failure(module) == (
            "Object Store Virtual Host tenant1::acme-object was not created: "
            "the array requires hostname for a virtual host in a realm."
        )
        _untouched(blade)

    @BOTH_MODES
    def test_empty_servers_refused(self, check_mode):
        module = _module(
            check_mode=check_mode, name="acme-old", rename="acme-object", servers=[]
        )
        blade = _blade(_namesakes())
        _run(module, blade)
        msg = _failure(module)
        assert "servers cannot be an empty list" in msg
        assert "Virtual Host acme-object" in msg
        _untouched(blade)

    @BOTH_MODES
    def test_unknown_server_refused(self, check_mode):
        module = _module(
            check_mode=check_mode,
            name="acme-old",
            rename="acme-object",
            servers=["nosuch"],
        )
        blade = _blade(_namesakes())
        _run(module, blade)
        assert _failure(module).startswith(
            "Object Store Virtual Host acme-object was not created: servers "
            "nosuch could not all be found."
        )
        _untouched(blade)

    def test_missing_default_server_refused(self):
        module = _module(name="acme-old", rename="acme-object")
        blade = _blade(servers=())
        _run(module, blade)
        msg = _failure(module)
        assert "Virtual Host acme-object was not created" in msg
        assert "the default object store server _array_server was not found" in msg
        _no_writes(blade)

    def test_refused_create_names_the_new_name(self):
        module = _module(name="acme-old", rename="acme-object")
        blade = _blade()
        blade.quirks["post_fails"] = "nothing"
        _run(module, blade)
        assert _failure(module) == (
            "Failed to add Object Store Virtual Host acme-object. " "Error: array error"
        )
        assert not blade.hosts

    def test_host_created_without_server_is_deleted_again(self):
        """The read-back after the create looks at the new name"""
        module = _module(name="acme-old", rename="acme-object")
        blade = _blade()
        blade.quirks["post_without_servers"] = True
        _run(module, blade)
        assert "Virtual Host acme-object was created but" in _failure(module)
        blade.delete_object_store_virtual_hosts.assert_called_once_with(
            names=["acme-object"]
        )
        assert not blade.hosts

    @BOTH_MODES
    def test_new_name_that_differs_only_in_case_creates_name(self, check_mode):
        """Not a rename: the host is created as name, with nothing added"""
        module = _module(check_mode=check_mode, name="acme-new", rename="ACME-NEW")
        blade = _blade()
        _run(module, blade)
        assert _changed(module) is True
        assert _lookups(blade)[:1] == ["acme-new"]
        if check_mode:
            _no_writes(blade)
        else:
            blade.post_object_store_virtual_hosts.assert_called_once_with(
                names=["acme-new"],
                object_store_virtual_host={"attached_servers": [_ref(DEFAULT_SERVER)]},
            )

    def test_create_without_a_new_name_is_unchanged(self):
        module = _module(name="acme-new")
        blade = _blade()
        _run(module, blade)
        blade.post_object_store_virtual_hosts.assert_called_once_with(
            names=["acme-new"],
            object_store_virtual_host={"attached_servers": [_ref(DEFAULT_SERVER)]},
        )
        assert _changed(module) is True

    def test_delete_with_neither_name_changes_nothing(self):
        module = _module(state="absent", name="acme-old", rename="acme-object")
        blade = _blade()
        _run(module, blade)
        _no_writes(blade)
        assert _lookups(blade) == ["acme-old"]
        assert _changed(module) is False

    def test_existing_host_is_still_renamed(self):
        module = _module(name="acme-s3", rename="acme-object")
        blade = _blade(_namesakes())
        _run(module, blade)
        blade.post_object_store_virtual_hosts.assert_not_called()
        blade.patch_object_store_virtual_hosts.assert_called_once_with(
            names=["acme-s3"], object_store_virtual_host={"name": "acme-object"}
        )
        assert _changed(module) is True
        assert blade.hosts["acme-object"].hostname == "b.acme.com"

    @BOTH_MODES
    def test_new_name_found_without_a_server_is_not_created_again(self, check_mode):
        """The new name exists: it is managed under that name, never created
        a second time, and not modified until a server is attached"""
        module = _module(
            check_mode=check_mode,
            name="acme-old",
            rename="acme-object",
            hostname="s3.acme.com",
        )
        blade = _blade({"acme-object": _vhost("acme-object", servers=[])})
        _run(module, blade)
        msg = _failure(module)
        assert "Virtual Host acme-object has no attached server" in msg
        assert "is not modified until one is attached" in msg
        _no_writes(blade)
        assert blade.hosts["acme-object"].hostname == "acme-object"

    @BOTH_MODES
    def test_new_name_found_without_a_server_gets_the_servers_of_the_task(
        self, check_mode
    ):
        """The attach is the only request: nothing is created or deleted"""
        module = _module(
            check_mode=check_mode,
            name="acme-old",
            rename="acme-object",
            servers=["tenant_a"],
        )
        blade = _blade({"acme-object": _vhost("acme-object", servers=[])})
        _run(module, blade)
        assert _changed(module) is True
        blade.post_object_store_virtual_hosts.assert_not_called()
        blade.delete_object_store_virtual_hosts.assert_not_called()
        if check_mode:
            _no_writes(blade)
        else:
            assert _bodies(blade) == [{"add_attached_servers": [_ref("tenant_a")]}]
            assert _attached(blade, "acme-object") == ["tenant_a"]

    def test_new_name_with_its_realm_in_another_letter_case(self):
        """The array reads the realm of a name without regard to case, so the
        default server of the realm is found for the new name as given"""
        module = _module(
            name="tenant1::acme-old",
            rename="TENANT1::acme-object",
            hostname="new.acme.com",
        )
        blade = _blade(_namesakes(), realm_defaults={"tenant1": "tenant1::s3srv2"})
        _run(module, blade)
        blade.get_realms_defaults.assert_called_once_with(realm_names=["TENANT1"])
        blade.post_object_store_virtual_hosts.assert_called_once_with(
            names=["TENANT1::acme-object"],
            object_store_virtual_host={
                "attached_servers": [_ref("tenant1::s3srv2")],
                "hostname": "new.acme.com",
            },
        )
        blade.patch_object_store_virtual_hosts.assert_not_called()
        assert _changed(module) is True


class TestNewNameWithALeadingColon:
    """A bare new name that starts with a colon is refused as it was given"""

    @BOTH_MODES
    @pytest.mark.parametrize("rename", [":acme-object", " :acme-object", ":"])
    def test_refused_with_the_name_as_given(self, check_mode, rename):
        module = _module(
            check_mode=check_mode,
            name="tenant1::acme-s3",
            rename=rename,
            hostname="new.acme.com",
            servers=["tenant1::s3srv", "tenant1::s3srv2"],
        )
        blade = _blade(_namesakes())
        _run(module, blade)
        assert _failure(module) == (
            "Cannot rename Object Store Virtual Host tenant1::acme-s3 to "
            "{0}: a new name given without a realm cannot start with a "
            "colon.".format(rename)
        )
        assert "tenant1:::" not in _failure(module)
        blade.get_object_store_virtual_hosts.assert_not_called()
        _untouched(blade)

    @BOTH_MODES
    def test_refused_when_neither_name_exists(self, check_mode):
        module = _module(
            check_mode=check_mode,
            name="tenant1::acme-old",
            rename=":acme-object",
            hostname="new.acme.com",
            servers=["tenant1::s3srv"],
        )
        blade = _blade(_namesakes())
        _run(module, blade)
        assert "to :acme-object: a new name given without a realm" in _failure(module)
        blade.get_object_store_virtual_hosts.assert_not_called()
        _untouched(blade)

    def test_qualified_new_name_keeps_the_scope_message(self):
        """A new name given with a realm is shown as it was given"""
        module = _module(name="tenant1::acme-s3", rename="tenant1:::acme-object")
        blade = _blade(_namesakes())
        _run(module, blade)
        msg = _failure(module)
        assert "tenant1::acme-s3 to tenant1:::acme-object: a rename cannot" in msg
        _untouched(blade)

    def test_colon_inside_a_bare_new_name_is_left_to_the_array(self):
        module = _module(name="tenant1::acme-s3", rename="acme:object")
        blade = _blade(_namesakes())
        _run(module, blade)
        blade.patch_object_store_virtual_hosts.assert_called_once_with(
            names=["tenant1::acme-s3"],
            object_store_virtual_host={"name": "tenant1::acme:object"},
        )
        assert _changed(module) is True

    def test_array_level_new_name_is_left_to_the_array(self):
        """Nothing is completed for an array-scoped host, so nothing is judged"""
        module = _module(name="acme-s3", rename=":acme-object")
        blade = _blade(_namesakes())
        _run(module, blade)
        blade.patch_object_store_virtual_hosts.assert_called_once_with(
            names=["acme-s3"], object_store_virtual_host={"name": ":acme-object"}
        )
        assert _changed(module) is True

    def test_delete_takes_no_notice_of_the_new_name(self):
        module = _module(state="absent", name="tenant1::acme-s3", rename=":acme-object")
        blade = _blade(_namesakes())
        _run(module, blade)
        blade.delete_object_store_virtual_hosts.assert_called_once_with(
            names=["tenant1::acme-s3"]
        )
        assert _changed(module) is True


# The reasons the name check of the collection gives in its warning.
LIST_OR_PATTERN = "the array reads a comma as a separator of names and * as a pattern"
EMPTY = "it is empty"
CONTROL_CHARACTER = "it holds a control character"
# What the array says to a request whose context names no array of the fleet.
NOT_IN_FLEET = "Cannot find array in fleet"


def _not_in_fleet(blade, context):
    """Make the array answer every read sent with that context as an array
    that does not have it in its fleet does."""
    inner = blade.get_object_store_virtual_hosts.side_effect

    def _get(**kwargs):
        if kwargs.get("context_names") == [context]:
            return _response(400, error=NOT_IN_FLEET)
        return inner(**kwargs)

    blade.get_object_store_virtual_hosts.side_effect = _get


class TestDeleteOfNoHost:
    """A delete of a virtual host that is not there reports no change"""

    def test_module_runs_with_the_name_helpers_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        assert (
            sys.modules[MOD].absent_unless_one_object_name
            is real_common.absent_unless_one_object_name
        )

    @BOTH_MODES
    @pytest.mark.parametrize(
        "name, label, reason",
        [
            ("acme-s3,tenant1::acme-s3", "name", LIST_OR_PATTERN),
            ("acme-s3,", "name", LIST_OR_PATTERN),
            (",acme-s3", "name", LIST_OR_PATTERN),
            ("acme-s3*", "name", LIST_OR_PATTERN),
            ("acme-*", "name", LIST_OR_PATTERN),
            ("*", "name", LIST_OR_PATTERN),
            ("tenant1::*", "name", LIST_OR_PATTERN),
            ("*::acme-s3", "name", LIST_OR_PATTERN),
            ("", "name", EMPTY),
            ("  ", "name", EMPTY),
            ("acme\ns3", "name", CONTROL_CHARACTER),
            ("tenant1::", "virtual host of name", EMPTY),
            ("tenant1::  ", "virtual host of name", EMPTY),
            ("::acme-s3", "realm of name", EMPTY),
            (" ::acme-s3", "realm of name", EMPTY),
        ],
    )
    def test_name_of_no_host_ends_the_delete_unchanged(
        self, check_mode, name, label, reason
    ):
        module = _module(check_mode=check_mode, state="absent", name=name)
        blade = _blade(_namesakes())
        _run(module, blade)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        value = name.rpartition("::")[0 if label.startswith("realm") else 2]
        if label == "name":
            value = name
        module.warn.assert_called_once_with(
            "{0} {1!r} is not the name of one object: {2}. "
            "Nothing was removed.".format(label, value, reason)
        )
        # settled before the array is contacted
        assert module.logins == 0
        assert blade.mock_calls == []
        assert sorted(blade.hosts) == ["acme-s3", "tenant1::acme-s3"]

    @BOTH_MODES
    def test_name_of_no_host_takes_no_notice_of_the_other_options(self, check_mode):
        module = _module(
            check_mode=check_mode,
            state="absent",
            name="acme-s3,",
            hostname="s3.acme.com",
            servers=[],
            rename="acme-*",
            context="peer1",
        )
        blade = _blade(_namesakes())
        _run(module, blade)
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once()
        assert module.logins == 0
        assert blade.mock_calls == []

    @BOTH_MODES
    @pytest.mark.parametrize("name", ["acme-s3,tenant1::acme-s3", "acme-*", "", "  "])
    def test_only_a_delete_is_settled_by_its_name(self, check_mode, name):
        """state=present is refused, or left to the array, as before"""
        module = _module(check_mode=check_mode, name=name, hostname="s3.acme.com")
        blade = _blade(_namesakes())
        _run(module, blade)
        module.warn.assert_not_called()
        msg = _failure(module)
        if name.strip():
            assert msg.startswith("name must be the name of one Object Store ")
            assert module.logins == 1
            blade.get_object_store_virtual_hosts.assert_not_called()
        else:
            assert msg == (
                "Failed to read Object Store Virtual Host {0}. "
                "Error: {1}".format(name, BLANK_NAME)
            )
        _untouched(blade)

    @BOTH_MODES
    @pytest.mark.parametrize(
        "name", ["acme-old", "tenant1::acme-old", "tenant9::acme-s3", "s3.acme.com"]
    )
    def test_missing_host_is_no_change_and_no_warning(self, check_mode, name):
        """A realm that does not exist holds no virtual host either"""
        module = _module(check_mode=check_mode, state="absent", name=name)
        blade = _blade(_namesakes())
        _run(module, blade)
        assert _changed(module) is False
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        _untouched(blade)

    @pytest.mark.parametrize(
        "name, stored",
        [
            (" acme-s3 ", "acme-s3"),
            ("ACME-S3", "acme-s3"),
            (" Tenant1::Acme-S3\n", "tenant1::acme-s3"),
        ],
    )
    def test_host_is_deleted_under_the_name_the_array_stores(self, name, stored):
        for check_mode in (True, False):
            module = _module(check_mode=check_mode, state="absent", name=name)
            blade = _blade(_namesakes())
            _run(module, blade)
            assert _changed(module) is True
            module.warn.assert_not_called()
            if check_mode:
                _no_writes(blade)
                continue
            blade.delete_object_store_virtual_hosts.assert_called_once_with(
                names=[stored]
            )
            assert sorted(blade.hosts) == sorted(set(_namesakes()) - set([stored]))

    def test_second_delete_is_no_change(self):
        blade = _blade(_namesakes())
        module = _module(state="absent")
        _run(module, blade)
        assert _changed(module) is True
        module = _module(state="absent")
        _run(module, blade)
        assert _changed(module) is False
        module.warn.assert_not_called()
        blade.delete_object_store_virtual_hosts.assert_called_once_with(
            names=["acme-s3"]
        )
        assert sorted(blade.hosts) == ["tenant1::acme-s3"]

    @BOTH_MODES
    def test_pattern_with_one_match_deletes_nothing(self, check_mode):
        """The array answers the look-up of acme-* with the one host acme-s3"""
        blade = _blade({"acme-s3": _vhost("acme-s3")})
        assert [
            item.name
            for item in blade.get_object_store_virtual_hosts(names=["acme-*"]).items
        ] == ["acme-s3"]
        blade.reset_mock()
        module = _module(check_mode=check_mode, state="absent", name="acme-*")
        _run(module, blade)
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once()
        assert blade.mock_calls == []
        assert sorted(blade.hosts) == ["acme-s3"]

    @BOTH_MODES
    def test_refused_read_still_fails(self, check_mode):
        """The state of the host is not known, so the delete is not ok"""
        module = _module(check_mode=check_mode, state="absent")
        blade = _blade(_namesakes())
        blade.get_object_store_virtual_hosts.side_effect = None
        blade.get_object_store_virtual_hosts.return_value = _response(
            403, error="Operation not permitted."
        )
        _run(module, blade)
        assert _failure(module) == (
            "Failed to read Object Store Virtual Host acme-s3. "
            "Error: Operation not permitted."
        )
        _untouched(blade)

    def test_delete_the_array_refuses_still_fails(self):
        module = _module(state="absent")
        blade = _blade(_namesakes())
        blade.delete_object_store_virtual_hosts.side_effect = None
        blade.delete_object_store_virtual_hosts.return_value = _response(
            400, error="Virtual host is in use."
        )
        _run(module, blade)
        assert _failure(module) == (
            "Failed to delete Object Store Virtual Host acme-s3. "
            "Error: Virtual host is in use."
        )


class TestDeleteBeforeAttachedServers:
    """Before REST 2.20 a delete takes no notice of hostname, servers, rename"""

    OPTIONS = [
        {"hostname": "s3.acme.com"},
        {"servers": ["tenant_a"]},
        {"servers": []},
        {"rename": "acme-object"},
        {"hostname": "s3.acme.com", "servers": ["tenant_a"], "rename": "acme-object"},
    ]

    @BOTH_MODES
    @pytest.mark.parametrize("options", OPTIONS)
    def test_existing_host_is_deleted(self, check_mode, options):
        module = _module(check_mode=check_mode, state="absent", **options)
        blade = _blade({"acme-s3": _vhost("acme-s3")})
        _run(module, blade, api_version="2.19")
        module.fail_json.assert_not_called()
        assert _changed(module) is True
        blade.post_object_store_virtual_hosts.assert_not_called()
        blade.patch_object_store_virtual_hosts.assert_not_called()
        if check_mode:
            blade.delete_object_store_virtual_hosts.assert_not_called()
        else:
            blade.delete_object_store_virtual_hosts.assert_called_once_with(
                names=["acme-s3"]
            )
            assert blade.hosts == {}

    @BOTH_MODES
    @pytest.mark.parametrize("options", OPTIONS)
    def test_missing_host_is_no_change(self, check_mode, options):
        module = _module(check_mode=check_mode, state="absent", **options)
        blade = _blade()
        _run(module, blade, api_version="2.19")
        module.fail_json.assert_not_called()
        assert _changed(module) is False
        module.warn.assert_not_called()
        _no_writes(blade)

    @BOTH_MODES
    @pytest.mark.parametrize("options", OPTIONS)
    def test_present_is_still_refused(self, check_mode, options):
        module = _module(check_mode=check_mode, **options)
        blade = _blade({"acme-s3": _vhost("acme-s3")})
        _run(module, blade, api_version="2.19")
        assert _failure(module) == (
            "hostname, servers and rename require FlashBlade REST 2.20 "
            "(Purity//FB 4.6.3) or higher"
        )
        assert blade.mock_calls == []

    @BOTH_MODES
    @pytest.mark.parametrize("api_version", ["2.17", "2.19"])
    @pytest.mark.parametrize("options", OPTIONS)
    def test_host_of_the_array_in_context_is_deleted(
        self, check_mode, api_version, options
    ):
        """From REST 2.17 the delete goes to the array that context names"""
        module = _module(
            check_mode=check_mode, state="absent", context="peer1", **options
        )
        blade = _blade({"acme-s3": _vhost("acme-s3")})
        _run(module, blade, api_version=api_version)
        module.fail_json.assert_not_called()
        assert _changed(module) is True
        blade.get_object_store_virtual_hosts.assert_called_once_with(
            names=["acme-s3"], context_names=["peer1"]
        )
        if check_mode:
            _no_writes(blade)
        else:
            blade.delete_object_store_virtual_hosts.assert_called_once_with(
                names=["acme-s3"], context_names=["peer1"]
            )

    @BOTH_MODES
    @pytest.mark.parametrize("api_version", ["2.15", "2.16"])
    @pytest.mark.parametrize("options", OPTIONS)
    def test_delete_with_a_context_the_array_cannot_take_stays_refused(
        self, check_mode, api_version, options
    ):
        """Before REST 2.17 no context is sent. A delete with the name of the
        array itself as context keeps its refusal for these options"""
        module = _module(
            check_mode=check_mode, state="absent", context=ARRAY, **options
        )
        blade = _blade({"acme-s3": _vhost("acme-s3")})
        _run(module, blade, api_version=api_version)
        assert _failure(module) == (
            "hostname, servers and rename require FlashBlade REST 2.20 "
            "(Purity//FB 4.6.3) or higher"
        )
        assert [call for call in blade.mock_calls if call[0] != "get_arrays"] == []
        assert sorted(blade.hosts) == ["acme-s3"]

    @BOTH_MODES
    @pytest.mark.parametrize("api_version", ["2.15", "2.16"])
    @pytest.mark.parametrize("options", OPTIONS)
    def test_delete_without_a_context_is_not_held_to_them(
        self, check_mode, api_version, options
    ):
        module = _module(check_mode=check_mode, state="absent", **options)
        blade = _blade({"acme-s3": _vhost("acme-s3")})
        _run(module, blade, api_version=api_version)
        module.fail_json.assert_not_called()
        assert _changed(module) is True
        if check_mode:
            _no_writes(blade)
        else:
            blade.delete_object_store_virtual_hosts.assert_called_once_with(
                names=["acme-s3"]
            )


class TestContextNotInFleet:
    """A context that names no array of the fleet fails the task as that"""

    MESSAGE = (
        "Array nofleet named in context is not in the fleet. "
        "Error: Cannot find array in fleet"
    )

    @BOTH_MODES
    @pytest.mark.parametrize("state", ["absent", "present"])
    def test_task_fails_with_the_array_named_in_context(self, check_mode, state):
        module = _module(
            check_mode=check_mode,
            state=state,
            context="nofleet",
            hostname="s3.acme.com",
        )
        blade = _blade(_namesakes())
        _not_in_fleet(blade, "nofleet")
        _run(module, blade)
        assert _failure(module) == self.MESSAGE
        blade.get_object_store_virtual_hosts.assert_called_once_with(
            names=["acme-s3"], context_names=["nofleet"]
        )
        _untouched(blade)

    def test_missing_host_on_a_fleet_member_is_no_change(self):
        module = _module(state="absent", name="acme-old", context="peer1")
        blade = _blade(_namesakes())
        _not_in_fleet(blade, "nofleet")
        _run(module, blade)
        assert _changed(module) is False
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()

    @BOTH_MODES
    def test_another_refusal_keeps_the_message_of_the_array(self, check_mode):
        module = _module(check_mode=check_mode, state="absent", context="peer1")
        blade = _blade(_namesakes())
        blade.get_object_store_virtual_hosts.side_effect = None
        blade.get_object_store_virtual_hosts.return_value = _response(
            403, error="Operation not permitted."
        )
        _run(module, blade)
        assert _failure(module) == (
            "Failed to read Object Store Virtual Host acme-s3. "
            "Error: Operation not permitted."
        )

    def test_array_before_fleets_sends_no_context(self):
        """Before REST 2.17 no context is sent: a task whose context is the
        name of the array itself is carried out on that array"""
        module = _module(state="absent", context=ARRAY)
        blade = _blade(_namesakes())
        _not_in_fleet(blade, ARRAY)
        _run(module, blade, api_version="2.16")
        assert _changed(module) is True
        blade.delete_object_store_virtual_hosts.assert_called_once_with(
            names=["acme-s3"]
        )


class TestContextOnEveryRequest:
    """Every request of a task goes to the array that context names"""

    TASKS = [
        {"state": "absent"},
        {"name": "new-s3", "hostname": "s3.new.acme.com", "servers": ["tenant_a"]},
        {"name": "new-s3"},
        {
            "hostname": "new.acme.com",
            "servers": ["tenant_b", "tenant_c"],
            "rename": "acme-object",
        },
        {"name": "tenant1::new-s3", "hostname": "s3.new.acme.com"},
    ]

    def _requests(self, context, task):
        module = _module(context=context, **task)
        blade = _blade(_namesakes(), realm_defaults={"tenant1": "tenant1::s3srv"})
        _run(module, blade)
        module.fail_json.assert_not_called()
        assert _changed(module) is True
        requests = [call for call in blade.mock_calls if call[0] != "get_fleets"]
        assert [
            call for call in requests if call[0].startswith(("post", "patch", "del"))
        ]
        return requests

    @pytest.mark.parametrize("task", TASKS)
    def test_with_a_context_every_request_carries_it(self, task):
        for call in self._requests("peer1", task):
            assert call[2].get("context_names") == ["peer1"], call

    @pytest.mark.parametrize("task", TASKS)
    def test_without_a_context_no_request_carries_one(self, task):
        for call in self._requests("", task):
            assert "context_names" not in call[2], call

    @pytest.mark.parametrize("context", ["", "peer1"])
    def test_check_mode_look_up_of_a_server_to_attach_goes_there_too(self, context):
        module = _module(check_mode=True, context=context, servers=["tenant_b"])
        blade = _blade(_namesakes())
        _run(module, blade)
        module.fail_json.assert_not_called()
        assert _changed(module) is True
        requests = [call for call in blade.mock_calls if call[0] != "get_fleets"]
        assert [call[0] for call in requests] == [
            "get_object_store_virtual_hosts",
            "get_servers",
        ]
        for call in requests:
            if context:
                assert call[2].get("context_names") == [context], call
            else:
                assert "context_names" not in call[2], call


WITHOUT_FLEETS = (
    "Array {0} named in context is not in the fleet. Error: Purity//FB on array "
    "array1 (REST API version {1}) has no fleets, which start with REST API "
    "version 2.17."
)
# Tasks of every state that an array before REST 2.20 can carry out, and one
# that it refuses for its options.
OLD_ARRAY_TASKS = [
    {"state": "absent"},
    {"state": "absent", "name": "acme-old"},
    {"state": "absent", "hostname": "s3.acme.com"},
    {"state": "present"},
    {"state": "present", "name": "acme-new"},
    {"state": "present", "servers": ["tenant_a"]},
]


class TestContextOnAnArrayWithoutFleets:
    """Before REST 2.17 no request carries the context, so a context that
    names another array fails the task instead of being ignored"""

    def test_module_runs_with_the_check_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        assert (
            sys.modules[MOD].fail_if_context_without_fleet
            is real_common.fail_if_context_without_fleet
        )

    @BOTH_MODES
    @pytest.mark.parametrize("api_version", ["2.15", "2.16"])
    @pytest.mark.parametrize("context", ["array2", "array1,array2", "fleet1", " "])
    @pytest.mark.parametrize("task", OLD_ARRAY_TASKS)
    def test_another_array_fails_before_anything_else_is_sent(
        self, task, context, api_version, check_mode
    ):
        module = _module(check_mode=check_mode, context=context, **task)
        blade = _blade({"acme-s3": _vhost("acme-s3")})
        _run(module, blade, api_version=api_version)
        assert _failure(module) == WITHOUT_FLEETS.format(context, api_version)
        assert [call[0] for call in blade.mock_calls] == ["get_arrays"]
        blade.get_arrays.assert_called_once_with()
        assert sorted(blade.hosts) == ["acme-s3"]

    @BOTH_MODES
    @pytest.mark.parametrize("api_version", ["2.15", "2.16"])
    @pytest.mark.parametrize("context", ["array1", "ARRAY1", " array1 "])
    @pytest.mark.parametrize(
        "task",
        [
            task
            for task in OLD_ARRAY_TASKS
            if not (task["state"] == "absent" and "hostname" in task)
        ],
    )
    def test_the_array_itself_is_the_task_without_a_context(
        self, task, context, api_version, check_mode
    ):
        """One delete differs, as before: with a context it stays refused for
        hostname, servers and rename, see TestDeleteBeforeAttachedServers"""
        runs = []
        for given in (context, ""):
            module = _module(check_mode=check_mode, context=given, **task)
            blade = _blade({"acme-s3": _vhost("acme-s3")})
            _run(module, blade, api_version=api_version)
            runs.append((module, blade))
        (module, blade), (plain, plain_blade) = runs
        assert module.exit_json.call_args_list == plain.exit_json.call_args_list
        assert module.fail_json.call_args_list == plain.fail_json.call_args_list
        assert blade.mock_calls[0][0] == "get_arrays"
        assert blade.mock_calls[1:] == plain_blade.mock_calls
        assert sorted(blade.hosts) == sorted(plain_blade.hosts)
        plain_blade.get_arrays.assert_not_called()
        for call in blade.mock_calls:
            assert "context_names" not in call[2], call

    @BOTH_MODES
    @pytest.mark.parametrize(
        "context, api_version",
        [
            ("", "2.15"),
            ("", "2.16"),
            ("", "2.17"),
            ("", "2.19"),
            ("", "2.30"),
            ("peer1", "2.17"),
            ("peer1", "2.19"),
            ("peer1", "2.30"),
        ],
    )
    @pytest.mark.parametrize("state", ["absent", "present"])
    def test_no_name_is_read_where_the_context_is_sent_or_not_given(
        self, state, context, api_version, check_mode
    ):
        module = _module(check_mode=check_mode, state=state, context=context)
        blade = _blade({"acme-s3": _vhost("acme-s3")})
        _run(module, blade, api_version=api_version)
        module.fail_json.assert_not_called()
        assert _changed(module) is (state == "absent")
        blade.get_arrays.assert_not_called()

    @BOTH_MODES
    @pytest.mark.parametrize("state", ["absent", "present"])
    @pytest.mark.parametrize(
        "answer, detail",
        [
            (
                _response(403, error="Operation not permitted."),
                "Operation not permitted.",
            ),
            (_response(200, items=[]), "The array returned no name."),
        ],
    )
    def test_name_of_the_array_that_cannot_be_read_fails_the_task(
        self, answer, detail, state, check_mode
    ):
        module = _module(check_mode=check_mode, state=state, context="array2")
        blade = _blade({"acme-s3": _vhost("acme-s3")})
        blade.get_arrays.return_value = answer
        _run(module, blade, api_version="2.16")
        assert _failure(module) == (
            "Failed to read the name of the array, which context array2 is "
            "compared with. Error: {0}".format(detail)
        )
        assert [call[0] for call in blade.mock_calls] == ["get_arrays"]

    @BOTH_MODES
    def test_delete_of_a_name_that_is_no_host_ends_before_the_check(self, check_mode):
        module = _module(
            check_mode=check_mode, state="absent", name="acme*", context="array2"
        )
        blade = _blade({"acme-s3": _vhost("acme-s3")})
        _run(module, blade, api_version="2.16")
        module.fail_json.assert_not_called()
        assert _changed(module) is False
        module.warn.assert_called_once()
        assert module.logins == 0
        assert blade.mock_calls == []


class TestServersGivenWithWhiteSpace:
    """White space around a server name is not part of it: such an entry is
    the attached server, not another one to attach and then detach"""

    @BOTH_MODES
    @pytest.mark.parametrize(
        "servers",
        [
            [" tenant_a ", "tenant_b"],
            ["tenant_a ", " TENANT_B"],
            ["\ttenant_a", "tenant_b\n"],
            [" tenant_a ", "tenant_a", "tenant_b"],
        ],
    )
    def test_attached_servers_given_with_white_space_are_no_change(
        self, check_mode, servers
    ):
        module = _module(check_mode=check_mode, servers=servers)
        blade = _blade({"acme-s3": _vhost("acme-s3", servers=["tenant_a", "tenant_b"])})
        _run(module, blade)
        module.fail_json.assert_not_called()
        assert _changed(module) is False
        _no_writes(blade)
        blade.get_servers.assert_not_called()
        assert _attached(blade, "acme-s3") == ["tenant_a", "tenant_b"]

    @BOTH_MODES
    def test_only_the_server_that_is_not_listed_is_detached(self, check_mode):
        module = _module(check_mode=check_mode, servers=[" tenant_a "])
        blade = _blade({"acme-s3": _vhost("acme-s3", servers=["tenant_a", "tenant_b"])})
        _run(module, blade)
        module.fail_json.assert_not_called()
        assert _changed(module) is True
        if check_mode:
            _no_writes(blade)
        else:
            assert _bodies(blade) == [{"remove_attached_servers": [_ref("tenant_b")]}]
            assert _attached(blade, "acme-s3") == ["tenant_a"]

    def test_new_server_is_attached_as_the_task_gives_it(self):
        """The request is the one sent before: the entry as it is given"""
        module = _module(servers=["tenant_a", " tenant_c "])
        blade = _blade({"acme-s3": _vhost("acme-s3", servers=["tenant_a"])})
        _run(module, blade)
        module.fail_json.assert_not_called()
        assert _changed(module) is True
        assert _bodies(blade) == [{"add_attached_servers": [_ref(" tenant_c ")]}]

    @BOTH_MODES
    def test_last_server_is_still_not_detached(self, check_mode):
        module = _module(check_mode=check_mode, servers=["  "])
        blade = _blade({"acme-s3": _vhost("acme-s3", servers=["tenant_a"])})
        _run(module, blade)
        assert "servers cannot contain an empty server name" in _failure(module)
        _no_writes(blade)


NO_SUCH_SERVER = (
    "Server {0}, which would be attached to Object Store Virtual Host acme-s3, "
    "does not exist. A real run fails unless the server is created first."
)
NOT_ONE_SERVER = (
    "Server {0}, which would be attached to Object Store Virtual Host acme-s3, "
    "is not the name of one server and was not looked up. A real run leaves it "
    "to the array."
)


def _warnings(module):
    """The warnings of a task, in order."""
    return [call[0][0] for call in module.warn.call_args_list]


class TestServersToAttachInCheckMode:
    """Check mode looks up the servers it would attach to an existing virtual
    host: the array refuses to attach one that does not exist. Such a server
    can be one that an earlier task of the play creates, so check mode warns
    and reports the change"""

    def _host(self):
        return _blade({"acme-s3": _vhost("acme-s3", servers=["tenant_a"])})

    @pytest.mark.parametrize("missing", ["nosuch", "NOSUCH", " nosuch "])
    def test_missing_server_is_a_warning_and_the_change_is_reported(self, missing):
        module = _module(check_mode=True, servers=["tenant_a", "tenant_b", missing])
        blade = self._host()
        _run(module, blade)
        module.fail_json.assert_not_called()
        assert _changed(module) is True
        assert _warnings(module) == [NO_SUCH_SERVER.format(missing)]
        _no_writes(blade)
        assert {"names": [missing.strip()]} in [
            call[1] for call in blade.get_servers.call_args_list
        ]
        assert _attached(blade, "acme-s3") == ["tenant_a"]

    def test_every_missing_server_has_its_warning(self):
        module = _module(check_mode=True, servers=["tenant_a", "nosuch1", "nosuch2"])
        blade = self._host()
        _run(module, blade)
        assert _changed(module) is True
        assert _warnings(module) == [
            NO_SUCH_SERVER.format("nosuch1"),
            NO_SUCH_SERVER.format("nosuch2"),
        ]
        _no_writes(blade)

    def test_missing_server_in_place_of_the_attached_one_is_a_warning(self):
        module = _module(check_mode=True, servers=["nosuch"])
        blade = self._host()
        _run(module, blade)
        module.fail_json.assert_not_called()
        assert _changed(module) is True
        assert _warnings(module) == [NO_SUCH_SERVER.format("nosuch")]
        _no_writes(blade)
        assert _attached(blade, "acme-s3") == ["tenant_a"]

    @pytest.mark.parametrize(
        "entry", ["tenant_b,tenant_c", "tenant_b,", "tenant_*", "tenant_b\ntenant_c"]
    )
    def test_entry_that_is_not_the_name_of_one_server_is_not_looked_up(self, entry):
        module = _module(check_mode=True, servers=["tenant_a", entry])
        blade = self._host()
        _run(module, blade)
        module.fail_json.assert_not_called()
        assert _changed(module) is True
        assert _warnings(module) == [NOT_ONE_SERVER.format(entry)]
        _no_writes(blade)
        blade.get_servers.assert_not_called()

    def test_existing_servers_are_looked_up_one_by_one(self):
        module = _module(
            check_mode=True, servers=["TENANT_A", "tenant_b", " Tenant_C "]
        )
        blade = self._host()
        _run(module, blade)
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        assert _changed(module) is True
        _no_writes(blade)
        assert [call[1] for call in blade.get_servers.call_args_list] == [
            {"names": ["Tenant_C"]},
            {"names": ["tenant_b"]},
        ]

    def test_read_of_a_server_the_array_refuses_is_a_warning(self):
        """The read is made in check mode only and says nothing about the
        server, so it does not fail a task that a real run completes"""
        module = _module(check_mode=True, servers=["tenant_a", "tenant_b"])
        blade = self._host()
        blade.get_servers.side_effect = None
        blade.get_servers.return_value = _response(
            403, error="Operation not permitted."
        )
        _run(module, blade)
        module.fail_json.assert_not_called()
        assert _changed(module) is True
        assert _warnings(module) == [
            "Server tenant_b, which would be attached to Object Store Virtual "
            "Host acme-s3, could not be looked up. Error: Operation not permitted."
        ]
        _no_writes(blade)

    def test_answer_without_a_server_is_not_taken_for_one(self):
        module = _module(check_mode=True, servers=["tenant_a", "tenant_b"])
        blade = self._host()
        blade.get_servers.side_effect = None
        blade.get_servers.return_value = _response(200, items=[])
        _run(module, blade)
        module.fail_json.assert_not_called()
        assert _changed(module) is True
        assert _warnings(module) == [NO_SUCH_SERVER.format("tenant_b")]

    @pytest.mark.parametrize(
        "servers", [["tenant_a"], ["TENANT_A"], ["tenant_a", "*"], None]
    )
    def test_nothing_to_attach_or_the_wildcard_is_not_looked_up(self, servers):
        module = _module(check_mode=True, servers=servers, hostname="new.acme.com")
        blade = self._host()
        _run(module, blade)
        module.fail_json.assert_not_called()
        assert _changed(module) is True
        blade.get_servers.assert_not_called()
        _no_writes(blade)

    def test_detach_alone_is_not_looked_up(self):
        module = _module(check_mode=True, servers=["tenant_b"])
        blade = _blade({"acme-s3": _vhost("acme-s3", servers=["tenant_a", "tenant_b"])})
        _run(module, blade)
        module.fail_json.assert_not_called()
        assert _changed(module) is True
        blade.get_servers.assert_not_called()

    @pytest.mark.parametrize(
        "servers", [["tenant_a", "tenant_b"], ["tenant_b"], ["tenant_a", "nosuch"]]
    )
    def test_real_run_looks_no_server_up(self, servers):
        """A real run sends what it sent before: the array answers the
        request that attaches the servers."""
        module = _module(servers=servers)
        blade = self._host()
        _run(module, blade)
        blade.get_servers.assert_not_called()
        assert _bodies(blade)[0] == {
            "add_attached_servers": [
                _ref(srv) for srv in sorted(servers) if srv != "tenant_a"
            ]
        }
