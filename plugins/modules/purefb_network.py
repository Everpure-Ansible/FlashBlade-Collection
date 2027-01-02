#!/usr/bin/python
# -*- coding: utf-8 -*-

# (c) 2017, Simon Dodsley (simon@everpuredata.com)
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function

__metaclass__ = type


ANSIBLE_METADATA = {
    "metadata_version": "1.1",
    "status": ["preview"],
    "supported_by": "community",
}


DOCUMENTATION = """
---
module: purefb_network
version_added: "1.0.0"
short_description:  Manage network interfaces in a Everpure FlashBlade
description:
    - This module manages network interfaces on Everpure FlashBlade.
    - When creating a network interface a subnet must already exist with
      a network prefix that covers the IP address of the interface being
      created.
    - An interface in a realm is named C(realm::name). Its subnet must first
      be shared with the realm using
      M(everpure.flashblade.purefb_resource_access).
    - To bring up an isolated realm, create an C(egress-only) interface in
      the realm first, point the realm's DNS at it with
      M(everpure.flashblade.purefb_dns), create the realm server with
      M(everpure.flashblade.purefb_server), then switch the interface to the
      C(data) service and attach the server. The interface, the DNS
      configuration and the server are all named with the realm, as
      C(realm::name). Tear down in the reverse order.
author: Everpure Ansible Team (@sdodsley) <pure-ansible-team@everpuredata.com>
options:
  name:
    description:
      - Interface Name.
      - An interface in a realm is named C(realm::name). A name without a
        realm is an array-level interface. It is never completed with a
        realm, so an administrator whose access is limited to a realm must
        use the realm-qualified name.
      - This is the name of one interface. A name with a C(*) or a comma,
        which the array reads as a pattern or as a list of names, is
        refused for I(state=present).
    required: true
    type: str
  state:
    description:
      - Create, delete or modifies a network interface.
      - C(absent) deletes one interface. No interface has a I(name) that is
        empty or holds a comma, C(*) or a control character such as a line
        break, so for such a name the task reports no change, with a
        warning, and deletes nothing. A task that removes reads one name with a
        comma before or after it, such as C(name,), as that name, as the array
        does.
    required: false
    default: present
    choices: [ "present", "absent" ]
    type: str
  address:
    description:
      - IP address of interface.
    required: false
    type: str
  services:
    description:
      - Define which service is configured for the interface.
      - Defaults to C(data) when creating an interface. When modifying an
        existing interface an omitted value leaves the current service
        unchanged.
      - C(egress-only) requires REST 2.19 (Purity//FB 4.6.1) and carries no
        server; C(sts) requires REST 2.17 (Purity//FB 4.5.6) and always
        uses the default C(_array_server).
      - C(sts) is refused for an interface in a realm, whether or not the
        interface exists, before the array is contacted and in check mode
        as well. An interface in a realm cannot use the default
        C(_array_server), so it would have no server.
      - An C(sts) interface that exists in a realm keeps the server it
        has, so an empty I(attached_server) is refused for it. One that
        the array reports without a server is not changed as it is. A task
        that names no server fails for it when it states an empty
        I(attached_server) or changes the address or I(rdma_enabled), and
        gives a warning when it has nothing to change. Set I(services) to
        C(egress-only), or remove the interface with I(state=absent).
      - Moving an interface off the C(data) service disables RDMA on it, and
        moving it to C(egress-only) also detaches any server, as the array
        requires.
    required: false
    choices: [ "data", "replication", "egress-only", "sts" ]
    type: str
  itype:
    description:
      - Type of interface.
    required: false
    choices: [ "vip" ]
    default: vip
    type: str
  attached_server:
    description:
        - Name of the server you want to attach to the interface
        - An interface and its server must be in the same realm, or both
          outside of any realm. The server of an interface named
          C(realm-1::foo) is given as C(realm-1::server-1). A server named
          without a realm is looked up in the realm of the interface, so
          C(server-1) is the same server there. A server of another realm,
          and a server of a realm on an array-level interface, is refused.
        - Only 1 server per Network Interface.
        - An C(egress-only) interface cannot have a server. To attach one
          to such an interface, set I(services) to C(data) in the same task.
        - Set to an empty string to detach the interface from its server.
          The array keeps the default C(_array_server) on C(data) and C(sts)
          interfaces, so an empty string on those is the same as
          C(_array_server).
        - An array-level interface that the array reports without a server,
          such as an C(egress-only) interface, is attached to the default
          C(_array_server) in the same request when it is switched to the
          C(data) or C(sts) service, unless the task names a server. A
          C(data) or C(sts) interface that is reported without a server is
          attached to C(_array_server) as well when the task states
          I(services) or an empty I(attached_server).
        - The default C(_array_server) is an array-level server and cannot
          be attached to an interface in a realm, so an interface in a
          realm has no default server. A C(data) interface in a realm
          therefore always names a server of its realm, and creating one,
          switching one to C(data) or detaching one without a server is
          refused. Use C(egress-only) for an interface in a realm that has
          no server.
        - A C(data) interface in a realm that the array reports without a
          server is not changed as it is. A task for it fails when it
          states the C(data) service or an empty I(attached_server), or
          when it changes the address or I(rdma_enabled) and names no
          server, and gives a warning when it has nothing to change. Set
          I(attached_server) to a server of the realm, or I(services) to
          C(egress-only), to repair such an interface.
        - A server that does not exist fails the task before anything is
          changed, in check mode as well.
        - Requires REST 2.16.
    required: false
    type: str
  rdma_enabled:
    description:
      - Enable RDMA on the interface. Only valid with the C(data) service.
      - When omitted, the array enables RDMA on a new C(data) interface and
        leaves an existing interface unchanged.
      - Requires REST 2.28 (Purity//FB 4.8.4).
    required: false
    type: bool
    version_added: "1.30.0"

extends_documentation_fragment:
    - everpure.flashblade.everpure.fb
"""

EXAMPLES = """
- name: Create new network interface named foo
  everpure.flashblade.purefb_network:
    name: foo
    address: 10.21.200.23
    state: present
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Create a data interface with RDMA disabled
  everpure.flashblade.purefb_network:
    name: foo
    address: 10.21.200.23
    services: data
    rdma_enabled: false
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Create an egress-only interface in realm realm-1, on a subnet shared with that realm
  everpure.flashblade.purefb_network:
    name: realm-1::egress
    address: 10.21.200.24
    services: egress-only
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Switch the realm interface to the data service and attach a server of its realm
  everpure.flashblade.purefb_network:
    name: realm-1::egress
    address: 10.21.200.24
    services: data
    attached_server: realm-1::server-1
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Create a data interface named foo in realm realm-1 with attached server server-1 of that realm
  everpure.flashblade.purefb_network:
    name: realm-1::foo
    address: 10.21.200.23
    attached_server: realm-1::server-1
    state: present
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Detach network interface foo from its server
  everpure.flashblade.purefb_network:
    name: foo
    address: 10.21.200.23
    attached_server: ""
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Create an STS interface for object identity federation
  everpure.flashblade.purefb_network:
    name: sts
    address: 10.21.200.25
    services: sts
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Change IP address of network interface named foo
  everpure.flashblade.purefb_network:
    name: foo
    state: present
    address: 10.21.200.123
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Delete network interface named foo
  everpure.flashblade.purefb_network:
    name: foo
    state: absent
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641
"""

RETURN = """
"""

HAS_PYPURECLIENT = True
try:
    from pypureclient.flashblade import NetworkInterface, NetworkInterfacePatch
except ImportError:
    HAS_PYPURECLIENT = False

from ansible.module_utils.basic import AnsibleModule
from ansible_collections.everpure.flashblade.plugins.module_utils.purefb import (
    get_system,
    purefb_argument_spec,
)
from ansible_collections.everpure.flashblade.plugins.module_utils.common import (
    absent_unless_one_object_name,
    get_error_message,
    get_rest_api_version,
)
from ansible_collections.everpure.flashblade.plugins.module_utils.version import (
    LooseVersion,
)

SERVERS_API_VERSION = "2.16"
STS_API_VERSION = "2.17"
EGRESS_ONLY_API_VERSION = "2.19"
REALMS_API_VERSION = "2.19"
RDMA_API_VERSION = "2.28"

DEFAULT_SERVER = "_array_server"


def _realm_of(name):
    """Return the realm of a realm::name name, empty for an array-level name."""
    return name.rpartition("::")[0]


def _same_name(first, second):
    """Tell whether two names are the same name on the array.

    The array matches a name without regard to case and to white space
    around it.
    """
    return first.strip().lower() == second.strip().lower()


def _absent_unless_one_interface(module):
    """End a delete for a name that no interface can have, with no change.

    An interface whose name is empty or holds a comma, * or a control
    character does not exist, so there is nothing to delete. The same holds
    for the realm and for the interface of a name given as realm::name: the
    name as a whole can pass although one of the two is empty. Nothing is
    read for this, and a task that does not delete is left to
    _single_name().
    """
    absent_unless_one_object_name(module, ["name"])
    realm, separator, iface = module.params["name"].rpartition("::")
    if separator:
        absent_unless_one_object_name(
            module, {"realm of name": realm, "interface of name": iface}
        )


def _single_name(module):
    """Refuse a name that the array does not read as the name of one interface.

    In a request the array reads * in a name as a pattern and a comma as a
    separator of names, so such a name reaches interfaces that only match
    it, or several at once. This module manages the one interface that has
    the name given, so the name is refused before anything is read. A
    delete for such a name has ended before this, see
    _absent_unless_one_interface().
    """
    name = module.params["name"]
    if "*" in name or "," in name:
        module.fail_json(
            msg="name must be the name of one network interface: in {0} the "
            "array reads * as a pattern and a comma as a separator of "
            "names.".format(name)
        )


def _is_missing(res, name):
    """Tell whether the answer to a look-up says that name does not exist.

    Only an answer without an object of that name, or the array's "does not
    exist", counts. An answer the array refuses or fails says nothing about
    the object, so it is not taken as missing.
    """
    if res.status_code == 200:
        return not [
            item
            for item in res.items
            if _same_name(str(getattr(item, "name", "")), name)
        ]
    return "does not exist" in str(get_error_message(res)).lower()


def get_iface(module, blade):
    """Return the interface called name, or None when it does not exist.

    Only the array's "does not exist" means that there is no such interface.
    Any other answer fails the task with the array's message: read as absent
    it would let state=absent report that there is nothing to delete, or
    state=present send a create for an interface that exists.
    """
    name = module.params["name"]
    res = blade.get_network_interfaces(names=[name])
    if res.status_code == 200:
        items = list(res.items)
        for item in items:
            if _same_name(str(getattr(item, "name", "")), name):
                return item
        if items:
            module.fail_json(
                msg="Failed to read Interface {0}: the array answered with "
                "{1}, which does not have that name.".format(
                    name,
                    ", ".join(str(getattr(item, "name", "")) for item in items[:5]),
                )
            )
        return None
    error = get_error_message(res)
    if "does not exist" in str(error).lower():
        return None
    module.fail_json(msg="Failed to read Interface {0}. Error: {1}".format(name, error))


def _attached_server_name(iface):
    """Name of the server an interface is attached to, or None.

    ``attached_servers`` is a list of references on the API, even though an
    interface can only carry one server.
    """
    attached = getattr(iface, "attached_servers", None) or []
    if not attached:
        return None
    return getattr(attached[0], "name", None)


def _server_in_sync(wanted, current, services):
    """Whether the attached server already matches what was asked for.

    ``wanted`` is the module option (``""`` means detach) and ``current`` the
    name on the array or None. ``services`` is the service list the interface
    will have after this run. The array never leaves a data or sts interface
    without a server: an empty list sent to either comes back as
    ``_array_server``, and moving an interface to egress-only detaches it on
    the array side. Treating those as in sync keeps a rerun from reporting
    a change it cannot make. The array matches a server name without regard
    to case, so a name that differs only in case is the server in place.
    """
    current = current or ""
    if _same_name(wanted, current):
        return True
    if wanted == "":
        if "egress-only" in services:
            return True
        if current == DEFAULT_SERVER and ("data" in services or "sts" in services):
            return True
    return False


def _wanted_server(module, iface_name):
    """Return attached_server as the array names that server.

    For an interface in a realm the array looks a server named without a
    realm up in the realm of the interface, never at array level, and
    reports it as realm::server. A bare name is therefore completed with the
    realm of the interface, for the comparison and for the request, so that
    it is not reported as a change on every run and names the same server
    for every administrator. The default _array_server is the one name the
    array always reads as the array-level server, so it is never completed.
    None and "" are returned as given.
    """
    server = module.params["attached_server"]
    realm = _realm_of(iface_name)
    if (
        server
        and realm
        and "::" not in server
        and not _same_name(server, DEFAULT_SERVER)
    ):
        return "{0}::{1}".format(realm, server)
    return server


def _server_note(module, server):
    """Say how a bare attached_server was completed, for a failure message."""
    given = module.params["attached_server"]
    if given and server and server != given:
        return (
            " attached_server {0} was looked up as {1}, in the realm of the "
            "interface.".format(given, server)
        )
    return ""


def _check_server_scope(module, iface_name):
    """Fail when attached_server names a server outside the realm of the interface.

    The array attaches an interface in a realm only to a server of that
    realm and an array-level interface only to an array-level server. It
    refuses any other pair when the request is sent, which check mode cannot
    foresee, so such a pair is refused before anything is written. A server
    named without a realm is a server of the realm of the interface, see
    _wanted_server, except for the default _array_server, which is always
    the array-level server.
    """
    server = module.params["attached_server"]
    if not server:
        return
    realm = _realm_of(iface_name)
    if "::" in server:
        server_realm = _realm_of(server)
    elif _same_name(server, DEFAULT_SERVER):
        server_realm = ""
    else:
        return
    if _same_name(server_realm, realm):
        return
    if realm:
        reason = (
            "an interface in realm {0} takes a server of that realm, named "
            "{0}::<server>".format(realm)
        )
    else:
        reason = (
            "an array-level interface takes an array-level server, and an "
            "interface for this server is named {0}::<interface>".format(server_realm)
        )
    module.fail_json(
        msg="Cannot attach interface {0} to server {1}: {2}.".format(
            iface_name, server, reason
        )
    )


def _require_server(module, blade, server):
    """Fail when the server an interface is to be attached to does not exist.

    The array refuses the request for a server it does not have, which check
    mode cannot foresee, so the server is looked up before a change is
    reported. A look-up the array does not answer is left to the request.
    """
    if _is_missing(blade.get_servers(names=[server]), server):
        module.fail_json(
            msg="Cannot attach interface {0} to server {1}: the server does "
            "not exist.{2}".format(
                module.params["name"], server, _server_note(module, server)
            )
        )


def _require_realm(module, blade, api_version):
    """Fail when a new interface is named into a realm that does not exist.

    The array refuses such a create, which check mode cannot foresee, so
    the realm is looked up before a change is reported. A look-up the array
    does not answer is left to the create request.
    """
    name = module.params["name"]
    realm = _realm_of(name)
    if not realm or LooseVersion(REALMS_API_VERSION) > LooseVersion(api_version):
        return
    if _is_missing(blade.get_realms(names=[realm]), realm):
        module.fail_json(
            msg="Interface {0} cannot be created: realm {1} does not "
            "exist.".format(name, realm)
        )


def _refuse_data_without_server(module, iface_name):
    """Fail for a data interface in a realm that would have no server.

    The array hands a new or a detached array-level data interface to
    _array_server. An interface in a realm has no such default, and a data
    interface without a server is not supported there, so the request is
    refused before it is sent, in check mode as well.
    """
    module.fail_json(
        msg="Interface {0} would be a data interface without a server, which "
        "is not supported for an interface in a realm: set attached_server "
        "to a server of realm {1}, or use services egress-only for an "
        "interface without a server.".format(iface_name, _realm_of(iface_name))
    )


def _data_without_server_found(module, iface_name, refused):
    """Report a data interface in a realm that the array holds without a server.

    The module cannot repair it, as an interface in a realm has no default
    server. A task that states the data service or an empty server asks for
    the interface as it is, which is not supported, and a task that changes
    something else would send a request for an interface that stays without
    a server, so both are refused, in check mode as well. A task that has
    nothing to send goes on with a warning.
    """
    msg = (
        "Interface {0} is a data interface without a server, which is not "
        "supported for an interface in a realm: set attached_server to a "
        "server of realm {1}, or services to egress-only for an interface "
        "without a server.".format(iface_name, _realm_of(iface_name))
    )
    if refused:
        module.fail_json(msg=msg)
    module.warn(msg)


def _refuse_sts_in_realm(module, iface_name):
    """Fail for an sts interface in a realm, which would have no server.

    An sts interface can only use the default server. That is an
    array-level server, which an interface in a realm cannot use, and this
    module names no other server for the sts service. The name and the
    service of the task decide this, so main() refuses such a task before
    the array is contacted, in check mode as well.
    """
    module.fail_json(
        msg="Interface {0} would be an sts interface without a server, which "
        "is not supported for an interface in a realm: an sts interface can "
        "only use the default server {1}, which an interface in a realm "
        "cannot use. Use services egress-only for an interface without a "
        "server.".format(iface_name, DEFAULT_SERVER)
    )


def _sts_without_server_found(module, iface_name, refused):
    """Report an sts interface in a realm that the array holds without a server.

    The module cannot give it a server. A task that states an empty server
    asks for the interface as it is, and a task that changes something else
    would send a request for an interface that stays without a server, so
    both are refused, in check mode as well. A task that has nothing to
    send goes on with a warning. Another service, or state=absent, is sent.
    """
    msg = (
        "Interface {0} is an sts interface without a server, which is not "
        "supported for an interface in a realm: set services to egress-only "
        "for an interface without a server, or remove the interface with "
        "state absent.".format(iface_name)
    )
    if refused:
        module.fail_json(msg=msg)
    module.warn(msg)


def create_iface(module, blade):
    """Create Network Interface"""
    changed = True
    name = module.params["name"]
    services = module.params["services"] or "data"
    server = _wanted_server(module, name)
    if _realm_of(name) and services == "sts":
        _refuse_sts_in_realm(module, name)
    if _realm_of(name) and services == "data" and not server:
        _refuse_data_without_server(module, name)
    if server:
        _require_server(module, blade, server)
    if not module.check_mode:
        kwargs = dict(
            address=module.params["address"],
            services=[services],
            type=module.params["itype"],
        )
        # An empty attached_server is the array default (data falls back to
        # _array_server, everything else has none), so only a name is sent.
        if server:
            kwargs["attached_servers"] = [{"name": server}]
        if module.params["rdma_enabled"] is not None:
            kwargs["rdma_enabled"] = module.params["rdma_enabled"]
        res = blade.post_network_interfaces(
            names=[name],
            network_interface=NetworkInterface(**kwargs),
        )
        if res.status_code != 200:
            module.fail_json(
                msg="Interface {0} creation failed. Error: {1}{2}".format(
                    name, get_error_message(res), _server_note(module, server)
                )
            )
    module.exit_json(changed=changed)


def _has_servers(api_version):
    """Tell whether an array of this REST version attaches interfaces to servers.

    A version that is not known is taken as one without servers, so that no
    server is named to an array that may not know the field.
    """
    return api_version is not None and LooseVersion(
        SERVERS_API_VERSION
    ) <= LooseVersion(api_version)


def _without_server(iface):
    """Tell whether the array reports the interface as attached to no server.

    Only an empty list of attached servers counts. An array that does not
    report the servers of its interfaces says nothing about them, so no
    server is named to it.
    """
    attached = getattr(iface, "attached_servers", None)
    return isinstance(attached, list) and not attached


def modify_iface(module, blade, api_version=None):
    """Modify Network Interface

    Everything that differs is sent in one PATCH. ``api_version`` is the
    REST version of the array, which main() passes in.
    """
    changed = False
    iface = get_iface(module, blade)
    patch = {}

    if module.params["address"] != iface.address:
        patch["address"] = module.params["address"]

    # An interface with no services assigned reports them as null
    current_services = getattr(iface, "services", None) or []
    wanted_services = current_services
    if module.params["services"]:
        wanted_services = [module.params["services"]]
        if sorted(wanted_services) != sorted(current_services):
            patch["services"] = wanted_services

    current_rdma = getattr(iface, "rdma_enabled", None)
    if module.params["rdma_enabled"] and "data" not in wanted_services:
        module.fail_json(msg="rdma_enabled is only supported with the data service.")
    if (
        module.params["rdma_enabled"] is not None
        and module.params["rdma_enabled"] != current_rdma
    ):
        patch["rdma_enabled"] = module.params["rdma_enabled"]
    # The array refuses to move an interface off the data service while RDMA
    # is on, so the same PATCH turns it off.
    if (
        "services" in patch
        and "data" in current_services
        and "data" not in wanted_services
        and current_rdma
    ):
        patch["rdma_enabled"] = False

    # Only move the interface when it is not already on the requested server.
    # An interface carries at most one attached server, but the API field is
    # a list, so the current name has to be pulled out of it.
    # The realm is the one of the name the array holds, and a server named
    # without a realm is compared and sent as a server of that realm.
    wanted_server = _wanted_server(module, iface.name)
    current_server = _attached_server_name(iface)
    if wanted_server is not None and not _server_in_sync(
        wanted_server, current_server, wanted_services
    ):
        if wanted_server:
            patch["attached_servers"] = [{"name": wanted_server}]
        else:
            patch["attached_servers"] = []

    # The array refuses a server on an egress-only interface. main() checks
    # the pair when the task names the service. With services left out the
    # service of the interface decides, as it does for rdma_enabled above,
    # so the pair is refused here instead of being reported as a change.
    if patch.get("attached_servers") and "egress-only" in wanted_services:
        module.fail_json(
            msg="Interface {0} is an egress-only interface, which cannot have "
            "an attached server: set services to data in the same task to "
            "attach {1}.".format(iface.name, wanted_server)
        )

    # A data interface in a realm has no default server to fall back on, so
    # a task that detaches one, or switches one to data without a server, is
    # refused here instead of being reported as a change.
    if _realm_of(iface.name) and "data" in wanted_services:
        detached = "attached_servers" in patch and not patch["attached_servers"]
        unserved = "services" in patch and not wanted_server and not current_server
        if detached or unserved:
            _refuse_data_without_server(module, iface.name)
        # A data interface that the array already reports without a server
        # is not passed over as unchanged, and no request is sent that
        # leaves it as it is: the task is refused when it states the
        # service or an empty server, or when it holds a change of the
        # address or of RDMA, and warned about when it has nothing to send.
        # A task that names a server repairs it.
        if "data" in current_services and not wanted_server and _without_server(iface):
            _data_without_server_found(
                module,
                iface.name,
                bool(module.params["services"]) or wanted_server == "" or bool(patch),
            )
    # An sts interface in a realm has no server it can use. main() refuses
    # a task that states the sts service before the array is contacted. A
    # task that leaves the service out is refused here when it detaches the
    # server of such an interface. One that the array already reports
    # without a server is not changed as it is: the task is refused when it
    # states an empty server or holds a change, and warned about when it
    # has nothing to send. Another service is sent, as is a named server.
    if _realm_of(iface.name) and "sts" in wanted_services:
        detached = "attached_servers" in patch and not patch["attached_servers"]
        if module.params["services"] or detached:
            _refuse_sts_in_realm(module, iface.name)
        if not wanted_server and _without_server(iface):
            _sts_without_server_found(
                module, iface.name, wanted_server == "" or bool(patch)
            )
    note = ""
    if patch.get("attached_servers"):
        _require_server(module, blade, wanted_server)
        note = _server_note(module, wanted_server)

    # The array gives a new data or sts interface the default server, but a
    # change of services alone does not attach one. An array-level interface
    # without a server that this task moves to data or sts is therefore
    # handed to the default server in the same request, unless the task
    # names a server. So is a data or sts interface that is already without
    # a server, when the task states the service or an empty server, which
    # on those services means the default server. A task that states
    # neither leaves the server alone. The default server is an array-level
    # server, so this is not done for an interface in a realm, and it is
    # done only when the array reports that the interface has no server.
    if (
        (module.params["services"] or wanted_server == "")
        and not _realm_of(iface.name)
        and ("data" in wanted_services or "sts" in wanted_services)
        and not wanted_server
        and _without_server(iface)
        and _has_servers(api_version)
    ):
        patch["attached_servers"] = [{"name": DEFAULT_SERVER}]

    if patch:
        changed = True
        if not module.check_mode:
            # Addressed by the name the array holds: it finds an interface
            # under a name in another case, but refuses to change one that
            # is addressed with its realm written in another case.
            res = blade.patch_network_interfaces(
                names=[iface.name],
                network_interface=NetworkInterfacePatch(**patch),
            )
            if res.status_code != 200:
                module.fail_json(
                    msg="Failed to modify Interface {0}. Error: {1}{2}".format(
                        module.params["name"], get_error_message(res), note
                    )
                )
    module.exit_json(changed=changed)


def delete_iface(module, blade, name=None):
    """Delete Network Interface

    ``name`` is the name the array holds for the interface, which main()
    passes in so that the interface is addressed as the array names it.
    """
    changed = True
    if not module.check_mode:
        res = blade.delete_network_interfaces(names=[name or module.params["name"]])
        if res.status_code != 200:
            module.fail_json(
                msg="Failed to delete network {0}. Error: {1}".format(
                    module.params["name"], get_error_message(res)
                )
            )
    module.exit_json(changed=changed)


def _check_versions(module, api_version):
    """Fail when an option needs a REST version the array does not have."""
    gates = (
        (
            module.params["attached_server"] is not None,
            "attached_server",
            SERVERS_API_VERSION,
        ),
        (module.params["services"] == "sts", "services sts", STS_API_VERSION),
        (
            module.params["services"] == "egress-only",
            "services egress-only",
            EGRESS_ONLY_API_VERSION,
        ),
        (module.params["rdma_enabled"] is not None, "rdma_enabled", RDMA_API_VERSION),
    )
    for used, option, minimum in gates:
        if used and LooseVersion(minimum) > LooseVersion(api_version):
            module.fail_json(
                msg="FlashBlade REST version {0} does not support {1} "
                "(requires {2}+).".format(api_version, option, minimum)
            )


def _check_options(module):
    """Refuse combinations the array rejects, before touching it."""
    services = module.params["services"]
    server = module.params["attached_server"]
    if module.params["rdma_enabled"] and services not in (None, "data"):
        module.fail_json(msg="rdma_enabled is only supported with the data service.")
    if services == "egress-only" and server:
        module.fail_json(msg="An egress-only interface cannot have an attached server.")
    if services == "sts" and server not in (None, "", DEFAULT_SERVER):
        module.fail_json(
            msg="An sts interface can only use the default server {0}.".format(
                DEFAULT_SERVER
            )
        )


def main():
    argument_spec = purefb_argument_spec()
    argument_spec.update(
        dict(
            name=dict(type="str", required=True),
            state=dict(type="str", default="present", choices=["present", "absent"]),
            address=dict(type="str"),
            services=dict(
                type="str", choices=["data", "replication", "egress-only", "sts"]
            ),
            itype=dict(type="str", default="vip", choices=["vip"]),
            attached_server=dict(type="str", required=False),
            rdma_enabled=dict(type="bool"),
        )
    )

    required_if = [["state", "present", ["address"]]]

    module = AnsibleModule(
        argument_spec, required_if=required_if, supports_check_mode=True
    )

    if not HAS_PYPURECLIENT:
        module.fail_json(msg="py-pure-client sdk is required for this module")
    state = module.params["state"]
    # No interface has a name that is empty or holds a comma, * or a control
    # character: for state=absent such an interface is absent, which is
    # settled before the array is contacted.
    _absent_unless_one_interface(module)
    # A task that creates or changes names one interface.
    _single_name(module)
    # An sts interface in a realm would have no server. The name and the
    # service of the task say so, whether or not the interface exists.
    if (
        state == "present"
        and module.params["services"] == "sts"
        and _realm_of(module.params["name"])
    ):
        _refuse_sts_in_realm(module, module.params["name"])
    blade = get_system(module)
    iface = get_iface(module, blade)

    api_version = get_rest_api_version(blade)
    if state == "present":
        _check_versions(module, api_version)
        _check_options(module)
        _check_server_scope(module, iface.name if iface else module.params["name"])

    if state == "present" and not iface:
        _require_realm(module, blade, api_version)
        create_iface(module, blade)
    elif state == "present" and iface:
        modify_iface(module, blade, api_version)
    elif state == "absent" and iface:
        delete_iface(module, blade, iface.name)
    elif state == "absent" and not iface:
        module.exit_json(changed=False)


if __name__ == "__main__":
    main()
