#!/usr/bin/python
# -*- coding: utf-8 -*-

# (c) 2024, Simon Dodsley (simon@everpuredata.com)
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function

__metaclass__ = type

ANSIBLE_METADATA = {
    "metadata_version": "1.1",
    "status": ["preview"],
    "supported_by": "community",
}

DOCUMENTATION = r"""
---
module: purefb_server
version_added: '1.20.0'
short_description: Manage FlashBlade servers
description:
- Add, update or delete FlashBlade servers
- Deleting a server also deletes the NFS directory service created with it.
  A local directory service attached to the server, including one created
  through I(create_local_directory_service), outlives the server and is
  removed with M(everpure.flashblade.purefb_local_ds).
- A server is not deleted while an object store virtual host is attached to
  it. A virtual host must stay attached to at least one object store server
  (Everpure support guidance for Purity//FB), so the delete is refused, in
  check mode as well, and the virtual hosts are named. Where the server is
  the only one attached to a virtual host, attach another server to that
  virtual host or delete the virtual host first. Then detach the server from
  every virtual host with M(everpure.flashblade.purefb_virtualhost) and
  delete it. The delete is also refused when the virtual hosts, or the
  servers attached to them, cannot be read. Applies from Purity//FB 4.6.3
  (REST 2.20), where virtual hosts have attached servers.
- A server is created in a realm by naming it C(realm::server). Its NFS
  directory service and its local directory service are in the same realm,
  and it needs I(dns) when it is created.
- An administrator whose access is limited to a realm must use the
  realm-qualified name. A name without a realm is not placed in, or resolved
  to, the realm of the administrator.
author:
- Everpure Ansible Team (@sdodsley) <pure-ansible-team@everpuredata.com>
options:
  name:
    description:
    - Name of the server
    - A server in a realm is named C(realm::server).
    - This is the name of one server. A name with a comma, which the array
      reads as a list of names, is refused for I(state=present).
    type: str
    required: true
  state:
    description:
    - Define whether the server should be added or deleted
    - C(absent) deletes one server. No server has a I(name) that is empty or
      holds a comma, C(*) or a control character such as a line break, so
      for such a name the task reports no change, with a warning, and
      deletes nothing. An array without servers (REST below 2.16) has no
      server to delete, so there the task reports no change as well. A task
      that removes reads one name with a comma before or after it, such as
      C(name,), as that name, as the array does.
    default: present
    choices: [ absent, present ]
    type: str
  dns:
    description:
    - The DNS configuration to be used for this server
    - A server in a realm needs a DNS configuration when it is created. It
      uses a DNS configuration of its own realm, named C(realm::dns), or an
      array-level DNS configuration that is shared with the realm through
      M(everpure.flashblade.purefb_resource_access).
    - A name without a realm always means the array-level DNS configuration,
      also where the realm of the server has one of the same name. Write the
      realm of a DNS configuration in the same case as in I(name); the array
      does not accept it in another case.
    - On an existing server the entries are compared with its DNS
      configurations without regard to case and to white space around a
      name.
    - A server uses one DNS configuration. A list that names more than one
      is refused for I(state=present).
    - An empty list (C([])) on an existing server asks the array to remove
      the DNS configuration from the server. When the server has one, the
      task reports a change and sends the empty list. Leave the option out
      to keep the DNS configuration the server has. On a server that is
      created an empty list is the same as leaving the option out.
    type: list
    elements: str
  directory_service:
    description:
    - The directory services of the server, to compare with what the array
      reports.
    - A server is created with one NFS directory service, named after the
      server with the suffix C(_nfs), and the directory services of a server
      cannot be changed through it. Nothing is sent for this option. The
      module fails, in check mode as well, when the names given are not the
      directory services of the server, or of the server about to be created.
    - Names are compared without regard to case. For a server in a realm a
      name without a realm is looked for in the realm of the server.
    type: list
    elements: str
  local_directory_service:
    description:
    - Name of an existing local directory service to associate with this server
    - A server in a realm takes a local directory service of its own realm,
      named C(realm::name). Write the realm in the same case as in I(name);
      the array does not accept it in another case.
    - Set to an empty string (C("")) to clear a previously assigned local directory
      service. This only applies on update; on create an empty string is treated the
      same as omitting the parameter.
    - Mutually exclusive with I(create_local_directory_service).
    - Only valid with REST 2.24 or higher
    type: str
  create_local_directory_service:
    description:
    - Name of a local directory service for the array to create and associate
      with this server.
    - For a server in a realm the name carries the realm of the server,
      C(realm::name), written in the same case as in I(name).
    - Only applies when the server is created. On an existing server the module
      checks that this is the local directory service attached and fails otherwise,
      since the array cannot create and attach one after the fact. Create it with
      M(everpure.flashblade.purefb_local_ds) and attach it with
      I(local_directory_service) instead.
    - The local directory service created this way is not deleted with the server.
      Remove it with M(everpure.flashblade.purefb_local_ds) after the server is gone.
    - Mutually exclusive with I(local_directory_service).
    - An empty string (C("")) is treated the same as omitting the parameter.
    - Only valid with REST 2.24 or higher
    type: str
    version_added: '1.30.0'
notes:
- Check mode reports the request the module would send. Whether the array
  accepts a DNS configuration or a local directory service for the server,
  or creates a server in a realm without I(dns), is only known when the
  request is sent. Where the array refuses a reference that is named outside
  the realm of the server, the module adds to its message what a server in
  that realm can use.
extends_documentation_fragment:
- everpure.flashblade.everpure.fb
"""

EXAMPLES = r"""
- name: Add server
  everpure.flashblade.purefb_server:
    name: myserver
    dns: mydns
    fb_url: 10.10.10.2
    api_token: T-68618f31-0c9e-4e57-aa44-5306a2cf10e3

- name: Add server and create its own local directory service
  everpure.flashblade.purefb_server:
    name: myserver
    create_local_directory_service: myserver-local
    fb_url: 10.10.10.2
    api_token: T-68618f31-0c9e-4e57-aa44-5306a2cf10e3

- name: Add server in realm myrealm with a DNS configuration of that realm
  everpure.flashblade.purefb_server:
    name: myrealm::myserver
    dns:
      - myrealm::mydns
    fb_url: 10.10.10.2
    api_token: T-68618f31-0c9e-4e57-aa44-5306a2cf10e3

- name: Detach the server from a virtual host that keeps another server
  everpure.flashblade.purefb_virtualhost:
    name: acme-s3
    servers:
      - otherserver
    fb_url: 10.10.10.2
    api_token: T-68618f31-0c9e-4e57-aa44-5306a2cf10e3

- name: Delete server
  everpure.flashblade.purefb_server:
    name: myserver
    state: absent
    fb_url: 10.10.10.2
    api_token: T-68618f31-0c9e-4e57-aa44-5306a2cf10e3

- name: Clear local directory service
  everpure.flashblade.purefb_server:
    name: myserver
    local_directory_service: ""
    fb_url: 10.10.10.2
    api_token: T-68618f31-0c9e-4e57-aa44-5306a2cf10e3
"""

RETURN = r"""
"""

HAS_PYPURECLIENT = True
try:
    from pypureclient.flashblade import Server, ServerPost, Reference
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
    same_object_name,
)
from ansible_collections.everpure.flashblade.plugins.module_utils.version import (
    LooseVersion,
)

MIN_REQUIRED_API_VERSION = "2.16"
LOCAL_DS_API_VERSION = "2.24"
VHOST_SERVERS_API_VERSION = "2.20"
WILDCARD_SERVER = "*"
# A server uses one DNS configuration
MAX_DNS = 1
LDS_OPTIONS = ("local_directory_service", "create_local_directory_service")
LDS_OPTIONS_MSG = "parameters are mutually exclusive: {0}".format("|".join(LDS_OPTIONS))


_UNSET = object()


def _field(obj, key, default=None):
    """Return a field of an SDK object or of a plain dict"""
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _reference_keys(ref):
    """Return the name and ID of a server or of a server reference"""
    return _field(ref, "name"), _field(ref, "id")


def _realm_of(name):
    """Return the realm of a realm::name name, empty for an array-level name"""
    return (name or "").rpartition("::")[0]


def _names(refs):
    """Return the names of the references a server holds"""
    names = []
    for ref in refs or []:
        name = _field(ref, "name")
        if name:
            names.append(str(name))
    return names


def _same_names(first, second):
    """Compare two lists of names as the array matches them, whatever the
    case"""
    return set(name.lower() for name in first) == set(name.lower() for name in second)


def _dns_names(module):
    """Return the DNS configurations that dns names, each once and as the
    task first gives it.

    The array matches a name whatever its case and the white space around
    it, so entries that differ only in that name one DNS configuration.
    """
    names = []
    seen = set()
    for name in module.params["dns"] or []:
        key = name.strip().lower()
        if key not in seen:
            seen.add(key)
            names.append(name)
    return names


def _one_dns(module):
    """Refuse a dns list that names more than one DNS configuration.

    A server uses one DNS configuration: a request that names more is not
    sent, and nothing the array holds can match such a list. It is refused
    before the array is contacted and in check mode as well.
    """
    names = _dns_names(module)
    if len(names) > MAX_DNS:
        module.fail_json(
            msg="dns names {0} DNS configurations ({1}): a server uses "
            "one.".format(len(names), ", ".join(names))
        )


def _absent_unless_one_server(module):
    """End a delete for a name that no server can have, with no change.

    A server whose name is empty or holds a comma, * or a control character
    does not exist, so there is nothing to delete. The same holds for the
    realm and for the server of a name given as realm::server: the name as
    a whole can pass although one of the two is empty. Nothing is read for
    this, and a task that does not delete is left to _single_name().
    """
    absent_unless_one_object_name(module, ["name"])
    realm, separator, server = module.params["name"].rpartition("::")
    if separator:
        absent_unless_one_object_name(
            module, {"realm of name": realm, "server of name": server}
        )


def _single_name(module):
    """Refuse a name that the array does not read as the name of one server.

    In a request the array reads a comma as a separator of names, so such a
    name is a list of servers, or one server named with a stray comma. This
    module manages the one server that has the name given, so the name is
    refused before any request and in check mode as well. A delete for such
    a name has ended before this, see _absent_unless_one_server().
    """
    name = module.params["name"]
    if "," in name:
        module.fail_json(
            msg="name must be the name of one server: in {0} the array reads "
            "a comma as a separator of names.".format(name)
        )


def _get_servers(module, blade):
    """Return the servers the name matches, none when there is no such server.

    Only the answer that the server does not exist means it is absent. Any
    other failed read is reported with the message of the array, so that no
    server is created, or reported as deleted, on a read that was refused.
    """
    res = blade.get_servers(names=[module.params["name"]])
    if res.status_code != 200:
        error = get_error_message(res)
        if "does not exist" not in str(error).lower():
            module.fail_json(
                msg="Failed to read server {0}. Error: {1}".format(
                    module.params["name"], error
                )
            )
        return []
    return list(res.items)


def _reference_error(res, server, dns=None, local_ds=None, new=False):
    """Return the error of a refused request, with the realm rule for the
    references of a server in a realm.

    The array answers a reference that a server in a realm cannot use with a
    message that does not mention the realm, for instance that the DNS
    configuration does not exist. The rule is added where the server is in a
    realm, the message is about that kind of reference and the request names
    one outside the realm, or creates a server without a DNS configuration.
    ``server`` is the name of the server as the task writes it. The array
    matches the realm in the name of a server whatever its case, and accepts
    the realm of a reference only as it is written in that name, so a
    reference that names the realm in another case is outside it.
    Nothing is refused here: an array-level DNS configuration that is shared
    with the realm is a valid reference, named without a realm.
    """
    error = get_error_message(res)
    realm = _realm_of(server)
    if not realm:
        return error
    text = str(error).lower()
    hint = ""
    if "dns" in text and (
        [name for name in dns or [] if _realm_of(name) != realm] or (new and not dns)
    ):
        hint += (
            " A server in realm {0} can only use a DNS configuration of that "
            "realm, named {0}::<name> with the realm written as in the name "
            "of the server, or an array-level DNS configuration, named "
            "without a realm, that is shared with the realm through "
            "purefb_resource_access.".format(realm)
        )
    if "local directory service" in text and local_ds and _realm_of(local_ds) != realm:
        hint += (
            " A server in realm {0} can only use a local directory service "
            "of that realm, named {0}::{1} with the realm written as in the "
            "name of the server.".format(realm, local_ds.rpartition("::")[2])
        )
    return "{0}{1}".format(error, hint)


def _check_directory_service(module, server, current, new=False):
    """Fail unless directory_service names the directory services of the
    server.

    The directory services of a server are created with it and are
    read-only afterwards: no request to create or change a server carries
    them, so the option cannot change anything and nothing is sent for it.
    It is compared with what the server has, or is created with, before any
    write and in check mode as well. On a server in a realm a name without a
    realm is compared in the realm of the server, where all its directory
    services are.
    """
    wanted = module.params["directory_service"]
    if wanted is None:
        return
    realm = _realm_of(server)
    qualified = [
        "{0}::{1}".format(realm, name) if realm and "::" not in name else name
        for name in wanted
    ]
    if _same_names(qualified, current):
        return
    if new:
        msg = "Server {0} is created with the directory service {1}, not {2}."
    else:
        msg = "The directory services of server {0} are {1}, not {2}."
    msg += (
        " The directory services of a server are created with it and cannot "
        "be changed with purefb_server: leave directory_service out, or name "
        "the directory services of the server."
    )
    module.fail_json(
        msg=msg.format(
            module.params["name"],
            ", ".join(current) or "none",
            ", ".join(wanted) or "none",
        )
    )


def _virtual_hosts_of_server(module, blade, servers):
    """Return the names of the object store virtual hosts attached to the
    servers the delete addresses: those with no other server attached, and
    those that are attached to other servers as well.

    The delete is only sent once it is known that no virtual host is
    attached, so the module stops when the virtual hosts or their attached
    servers cannot be read, and an attached server that cannot be identified
    counts as one of the servers to delete. The wildcard * is not a server
    and never counts as another one.

    ``servers`` is every server the lookup of the name returned. Server
    names are not case sensitive, so each of them is compared, by ID and by
    name.
    """
    name = module.params["name"]
    res = blade.get_object_store_virtual_hosts()
    if res.status_code != 200:
        module.fail_json(
            msg="Server {0} was not deleted: failed to list the object store "
            "virtual hosts to check that none is attached to it. "
            "Error: {1}".format(name, get_error_message(res))
        )
    names = set([name.lower()])
    ids = set()
    for server in servers:
        server_name, server_id = _reference_keys(server)
        if server_name:
            names.add(str(server_name).lower())
        if server_id:
            ids.add(server_id)
    sole = []
    shared = []
    unknown = []
    for vhost in list(res.items):
        refs = _field(vhost, "attached_servers", _UNSET)
        if refs is _UNSET:
            # The client speaks a REST version without attached servers
            unknown.append(str(_field(vhost, "name")))
            continue
        attached = False
        others = False
        for ref in refs or []:
            ref_name, ref_id = _reference_keys(ref)
            if ref_id is not None and ref_id in ids:
                attached = True
            elif ref_name is not None and str(ref_name).lower() in names:
                attached = True
            elif ref_name is None and (ref_id is None or not ids):
                attached = True
            elif ref_name != WILDCARD_SERVER:
                others = True
        if attached:
            (shared if others else sole).append(str(_field(vhost, "name")))
    if unknown:
        module.fail_json(
            msg="Server {0} was not deleted: the servers attached to the "
            "object store virtual hosts {1} are not reported to this client, "
            "so it cannot be checked that none of them is attached to the "
            "server. Use a py-pure-client release that supports REST {2} or "
            "higher.".format(
                name, ", ".join(sorted(unknown)), VHOST_SERVERS_API_VERSION
            )
        )
    return sorted(sole), sorted(shared)


def delete_server(module, blade, api_version, servers):
    """Delete server object, unless a virtual host is attached to it"""
    changed = True
    if LooseVersion(VHOST_SERVERS_API_VERSION) <= LooseVersion(api_version):
        # Neither the delete nor any change to a virtual host is sent while
        # a virtual host is attached to the server, whatever the array would
        # do with the attachment.
        sole, shared = _virtual_hosts_of_server(module, blade, servers)
        if sole or shared:
            msg = (
                "Server {0} was not deleted because it is attached to object "
                "store virtual hosts. A virtual host must stay attached to at "
                "least one object store server (Everpure support guidance "
                "for Purity//FB).".format(module.params["name"])
            )
            if sole:
                msg += (
                    " It is the only server attached to {0}: attach another "
                    "server to each of these virtual hosts and detach this "
                    "one, or delete them, first.".format(", ".join(sole))
                )
            if shared:
                msg += (
                    " It is attached along with other servers to {0}: detach "
                    "it from each of these virtual hosts with "
                    "purefb_virtualhost first.".format(", ".join(shared))
                )
            module.fail_json(msg=msg)
    if len(servers) > 1:
        # Nothing in the task picks one of them, so none is deleted
        module.fail_json(
            msg="Server {0} was not deleted: the array answered the name "
            "with {1} servers.".format(module.params["name"], len(servers))
        )
    # The read finds a server whatever the letter case of the name and the
    # white space around it, so the delete names it as the array stores it.
    # A server the array returns under any other name is addressed as the
    # task names it, which leaves the meaning of that name to the array.
    stored_name = _field(servers[0], "name")
    if not same_object_name(stored_name, module.params["name"]):
        stored_name = module.params["name"]
    if not module.check_mode:
        res = blade.delete_servers(
            names=[stored_name], cascade_delete="directory-services"
        )
        if res.status_code != 200:
            module.fail_json(
                msg="Failed to delete server {0}. Error: {1}".format(
                    module.params["name"],
                    get_error_message(res),
                )
            )
    module.exit_json(changed=changed)


def update_server(module, blade, server_info):
    """Update server object"""
    changed = False
    # The array matches names whatever their case and returns them as they
    # are stored: the directory services are compared in the realm of the
    # stored name, and references are compared without regard to case. A
    # refused reference is explained with the name of the task, which is
    # what the array compares its realm with.
    stored_name = _field(server_info, "name") or module.params["name"]
    current_lds = _field(_field(server_info, "local_directory_service"), "name")
    if module.params["create_local_directory_service"]:
        # create_local_directory_service is a create-time parameter; the array
        # cannot create and attach an LDS to a server that already exists.
        # Accept a matching attachment as idempotent, otherwise fail rather
        # than silently hiding the drift.
        if (current_lds or "").lower() != module.params[
            "create_local_directory_service"
        ].lower():
            module.fail_json(
                msg="Server {0} already exists and its local directory service "
                "is {1}, not {2}. A local directory service can only be created "
                "with the server; create it with purefb_local_ds and attach it "
                "with local_directory_service instead.".format(
                    module.params["name"],
                    current_lds or "not set",
                    module.params["create_local_directory_service"],
                )
            )
    # Decided before any change is sent or reported
    _check_directory_service(
        module, stored_name, _names(_field(server_info, "directory_services"))
    )
    if module.params["dns"] is not None:
        # The array takes no notice of white space around a name, so an
        # entry given with it is the DNS configuration the server has.
        if not _same_names(
            [name.strip() for name in module.params["dns"]],
            _names(_field(server_info, "dns")),
        ):
            changed = True
            if not module.check_mode:
                res = blade.patch_servers(
                    names=[module.params["name"]],
                    server=Server(dns=[Reference(name=d) for d in _dns_names(module)]),
                )
                if res.status_code != 200:
                    module.fail_json(
                        msg="Failed to update DNS config for server {0}. Error: {1}".format(
                            module.params["name"],
                            _reference_error(
                                res,
                                module.params["name"],
                                dns=module.params["dns"],
                            ),
                        )
                    )
    if module.params["local_directory_service"] is not None:
        # "" clears the field, so clearing an already-unset field is a no-op
        if (
            module.params["local_directory_service"].lower()
            != (current_lds or "").lower()
        ):
            changed = True
            if not module.check_mode:
                res = blade.patch_servers(
                    names=[module.params["name"]],
                    server=Server(
                        local_directory_service=Reference(
                            name=module.params["local_directory_service"]
                        )
                    ),
                )
                if res.status_code != 200:
                    module.fail_json(
                        msg="Failed to update local directory service for server {0}. Error: {1}".format(
                            module.params["name"],
                            _reference_error(
                                res,
                                module.params["name"],
                                local_ds=module.params["local_directory_service"],
                            ),
                        )
                    )
    module.exit_json(changed=changed)


def add_server(module, blade):
    """Add server object"""
    changed = True
    final_dns = []
    # The array creates the server with this one directory service, named in
    # create_ds, so a task that expects another one is refused before the
    # server is created
    _check_directory_service(
        module, module.params["name"], [module.params["name"] + "_nfs"], new=True
    )
    if not module.check_mode:
        for dns in _dns_names(module):
            final_dns.append(Reference(name=dns))
        server_kwargs = {}
        if final_dns:
            server_kwargs["dns"] = final_dns
        if module.params["local_directory_service"]:
            server_kwargs["local_directory_service"] = Reference(
                name=module.params["local_directory_service"]
            )
        server = ServerPost(**server_kwargs)
        post_kwargs = {}
        if module.params["create_local_directory_service"]:
            # query parameter, never also set ServerPost.local_directory_service
            post_kwargs["create_local_directory_service"] = module.params[
                "create_local_directory_service"
            ]
        res = blade.post_servers(
            names=[module.params["name"]],
            server=server,
            create_ds=module.params["name"] + "_nfs",
            **post_kwargs
        )
        if res.status_code != 200:
            module.fail_json(
                msg="Failed to add server {0}. Error: {1}".format(
                    module.params["name"],
                    _reference_error(
                        res,
                        module.params["name"],
                        dns=module.params["dns"],
                        local_ds=module.params["local_directory_service"]
                        or module.params["create_local_directory_service"],
                        new=True,
                    ),
                )
            )
    module.exit_json(changed=changed)


def main():
    argument_spec = purefb_argument_spec()
    argument_spec.update(
        dict(
            state=dict(type="str", default="present", choices=["absent", "present"]),
            name=dict(type="str", required=True),
            dns=dict(type="list", elements="str"),
            directory_service=dict(type="list", elements="str"),
            local_directory_service=dict(type="str"),
            create_local_directory_service=dict(type="str"),
        )
    )

    module = AnsibleModule(argument_spec, supports_check_mode=True)
    # The API refuses these two together: one names an existing local
    # directory service to attach, the other one to create with the server.
    # A delete uses neither option, so the pair is refused for
    # state=present only, before anything else is looked at.
    if module.params["state"] == "present" and all(
        module.params[option] is not None for option in LDS_OPTIONS
    ):
        module.fail_json(msg=LDS_OPTIONS_MSG)
    if not HAS_PYPURECLIENT:
        module.fail_json(msg="py-pure-client sdk is required for this module")
    state = module.params["state"]
    # No server has a name that is empty or holds a comma, * or a control
    # character: for state=absent such a server is absent, which is settled
    # before the array is contacted.
    _absent_unless_one_server(module)
    # A task that creates or changes names one server: decided from the
    # name alone, before the array is contacted
    _single_name(module)
    if state == "present":
        # A delete takes no notice of dns
        _one_dns(module)
    blade = get_system(module)
    api_version = get_rest_api_version(blade)
    if LooseVersion(MIN_REQUIRED_API_VERSION) > LooseVersion(api_version):
        if state == "absent":
            # An array without servers has no server to delete
            module.exit_json(changed=False)
        module.fail_json(
            msg="FlashBlade REST version not supported. "
            "Minimum version required: {0}".format(MIN_REQUIRED_API_VERSION)
        )
    # local_directory_service treats "" as a request to clear the LDS on
    # update, so any given value needs the 2.24 API. For
    # create_local_directory_service "" is the same as omitting it, as in
    # add_server and update_server, so only a name trips the gate. A delete
    # uses neither option, so the gate is for state=present only.
    lds_options_given = []
    if module.params["local_directory_service"] is not None:
        lds_options_given.append("local_directory_service")
    if module.params["create_local_directory_service"]:
        lds_options_given.append("create_local_directory_service")
    if (
        state == "present"
        and lds_options_given
        and LooseVersion(LOCAL_DS_API_VERSION) > LooseVersion(api_version)
    ):
        module.fail_json(
            msg="FlashBlade REST version {0} does not support "
            "{1} (requires {2} or higher).".format(
                api_version, lds_options_given[0], LOCAL_DS_API_VERSION
            )
        )

    servers = _get_servers(module, blade)

    if not servers and state == "present":
        add_server(module, blade)
    elif servers and state == "present":
        update_server(module, blade, servers[0])
    elif servers and state == "absent":
        delete_server(module, blade, api_version, servers)

    module.exit_json(changed=False)


if __name__ == "__main__":
    main()
