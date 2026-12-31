#!/usr/bin/python
# -*- coding: utf-8 -*-

# (c) 2021, Simon Dodsley (simon@everpuredata.com)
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
module: purefb_virtualhost
version_added: '1.6.0'
short_description: Manage FlashBlade Object Store Virtual Hosts
description:
- Add, modify or delete FlashBlade Object Store Virtual Hosts
- The built-in I(s3.amazonaws.com) virtual host cannot be deleted or
  modified by this module.
- From Purity//FB 4.6.3 (REST 2.20) a virtual host is attached to object
  store servers. Following Everpure support guidance for Purity//FB a
  virtual host must stay attached to at least one object store server, so
  this module never creates a virtual host without an attached server and
  never detaches the last server from one. Use I(state=absent) to remove a
  virtual host.
- A virtual host in a realm is named C(realm::host). Its servers are given
  in the same form and belong to the same realm. A new name is given in
  the same form, or as a bare name, which is taken as a name in the realm
  of the virtual host. A realm-scoped administrator must use the
  realm-qualified form for I(name) and I(servers) as well. A bare name is
  not placed in, or resolved to, the realm of the administrator.
author:
- Everpure Ansible Team (@sdodsley) <pure-ansible-team@everpuredata.com>
options:
  name:
    description:
    - Name of the Object Store Virtual Host
    - Before REST 2.20 the name is also the hostname or domain by which the
      array can be addressed for virtual hosted-style S3 requests.
    - A realm-scoped virtual host is named C(realm::host). Such a name
      cannot contain dots and the array requires I(hostname) for it.
    - Names are not case sensitive. I(name) is never completed with a realm.
    - This is the name of one virtual host. A name with a C(*) or a comma,
      which the array reads as a pattern or as a list of names, is refused,
      for I(rename) as well.
    - With I(state=absent) such a name, like an empty one, is the name of
      no virtual host. Nothing is deleted and the task reports no change,
      with a warning.
    type: str
    required: true
  hostname:
    description:
    - Hostname by which the array can be addressed for virtual hosted-style
      S3 requests.
    - Cannot exceed 255 characters, cannot be an IP address, and cannot be a
      superset or subset of an existing hostname with the same root.
    - When omitted on creation of an array-scoped virtual host the array
      sets the hostname to I(name). The array requires a hostname for
      realm-scoped virtual hosts, so a realm-scoped virtual host is not
      created without one.
    - Requires Purity//FB 4.6.3 or higher (REST 2.20).
    type: str
    version_added: '1.30.0'
  servers:
    description:
    - Exact list of object store servers allowed to use this virtual host.
    - Servers are attached and detached so that the attached set matches
      this list. New servers are attached before any other is detached.
    - Server names are not case sensitive, and white space around a name is
      not part of it.
    - Check mode looks up each server that would be attached to an existing
      virtual host and warns about one that does not exist, as the array
      refuses to attach it in a real run.
    - A realm-scoped virtual host can only be attached to servers of its
      own realm, named C(realm::server), and an array-scoped virtual host
      only to servers outside of any realm. Any other server is refused
      before anything is changed.
    - A virtual host must stay attached to at least one object store
      server, so an empty list is refused. List the servers that should
      stay attached, or use I(state=absent) to remove the virtual host.
    - When omitted on creation the module attaches the default object
      store server. That is C(_array_server) for an array-scoped virtual
      host and the default object store server of the realm for a
      realm-scoped one (see I(default_object_server) of
      M(everpure.flashblade.purefb_realm)). The virtual host is not created
      when there is no default object store server.
    - When omitted for an existing virtual host the attached servers are
      left unchanged. An existing virtual host that has no attached server
      is not modified until I(servers) names a server to attach.
    - Requires Purity//FB 4.6.3 or higher (REST 2.20). Earlier versions
      have no attached servers and are not affected.
    type: list
    elements: str
    version_added: '1.30.0'
  rename:
    description:
    - New name for the Object Store Virtual Host.
    - A rename cannot move a virtual host into or out of a realm. The new
      name of a realm-scoped virtual host is given as C(realm::newname)
      with the realm of I(name), or as a bare name, which is taken as a
      name in that realm. The new name of an array-scoped virtual host is
      given without a realm. A new name in another realm, or a realm on
      the new name of an array-scoped virtual host, is refused before
      anything is changed. So is a bare new name that starts with a colon
      for a virtual host in a realm.
    - Names are not case sensitive, so a new name that differs from
      I(name) only in letter case is not a rename. The array refuses a new
      name that contains dots.
    - When no virtual host called I(name) exists but one called I(rename)
      does, the rename is treated as already done and the host is managed
      under its new name, so a rename task can be re-run.
    - When neither exists the virtual host is created with the new name.
      An array-scoped virtual host created this way without I(hostname)
      gets I(name) as its hostname.
    - When both exist the task fails before anything is changed.
    - Requires Purity//FB 4.6.3 or higher (REST 2.20).
    type: str
    version_added: '1.30.0'
  state:
    description:
    - Define whether the Object Store Virtual Host should be added or deleted
    - I(state=absent) reports no change for a virtual host that does not
      exist. It takes no notice of I(hostname), I(servers) and I(rename),
      unless I(context) is given on an array before REST 2.17.
    default: present
    choices: [ absent, present ]
    type: str
  context:
    description:
    - Name of fleet member on which to perform the operation.
    - This requires the array receiving the request is a member of a fleet
      and the context name to be a member of the same fleet.
    - An array on a Purity//FB version without fleets (REST API below 2.17)
      is in no fleet. There the task fails, unless the context is the name
      of that array itself.
    type: str
    default: ""
    version_added: "1.22.0"
extends_documentation_fragment:
- everpure.flashblade.everpure.fb
"""

EXAMPLES = r"""
- name: Add Object Store Virtual Host attached to the default object store server
  everpure.flashblade.purefb_virtualhost:
    name: "s3.acme.com"
    fb_url: 10.10.10.2
    api_token: T-68618f31-0c9e-4e57-aa44-5306a2cf10e3

- name: Add Object Store Virtual Host with a hostname and explicit servers
  everpure.flashblade.purefb_virtualhost:
    name: "acme-s3"
    hostname: "s3.acme.com"
    servers:
      - tenant_a
      - tenant_b
    fb_url: 10.10.10.2
    api_token: T-68618f31-0c9e-4e57-aa44-5306a2cf10e3

- name: Add realm-scoped Object Store Virtual Host attached to a server of the realm
  everpure.flashblade.purefb_virtualhost:
    name: "tenant1::acme-s3"
    hostname: "s3.tenant1.acme.com"
    servers:
      - "tenant1::s3srv"
    fb_url: 10.10.10.2
    api_token: T-68618f31-0c9e-4e57-aa44-5306a2cf10e3

# A virtual host must stay attached to at least one object store server, so
# an empty servers list is refused. List the servers that should stay
# attached, or delete the virtual host.
- name: Leave only tenant_a attached to an Object Store Virtual Host
  everpure.flashblade.purefb_virtualhost:
    name: "acme-s3"
    servers:
      - tenant_a
    fb_url: 10.10.10.2
    api_token: T-68618f31-0c9e-4e57-aa44-5306a2cf10e3

- name: Rename Object Store Virtual Host
  everpure.flashblade.purefb_virtualhost:
    name: "acme-s3"
    rename: "acme-object"
    fb_url: 10.10.10.2
    api_token: T-68618f31-0c9e-4e57-aa44-5306a2cf10e3

# A bare new name is a name in the realm of the virtual host, so this is
# the same request as rename "tenant1::acme-object".
- name: Rename realm-scoped Object Store Virtual Host within its realm
  everpure.flashblade.purefb_virtualhost:
    name: "tenant1::acme-s3"
    rename: "acme-object"
    fb_url: 10.10.10.2
    api_token: T-68618f31-0c9e-4e57-aa44-5306a2cf10e3

- name: Delete Object Store Virtual Host
  everpure.flashblade.purefb_virtualhost:
    name: "nohost.acme.com"
    state: absent
    fb_url: 10.10.10.2
    api_token: T-68618f31-0c9e-4e57-aa44-5306a2cf10e3
"""

RETURN = r"""
"""

HAS_PYPURECLIENT = True
try:
    from pypureclient.flashblade import (
        ObjectStoreVirtualHost,
        ObjectStoreVirtualHostPatch,
        Reference,
    )
except ImportError:
    HAS_PYPURECLIENT = False

from ansible.module_utils.basic import AnsibleModule
from ansible_collections.everpure.flashblade.plugins.module_utils.purefb import (
    get_system,
    purefb_argument_spec,
)
from ansible_collections.everpure.flashblade.plugins.module_utils.version import (
    LooseVersion,
)
from ansible_collections.everpure.flashblade.plugins.module_utils.common import (
    absent_unless_one_object_name,
    context_not_in_fleet,
    fail_if_context_without_fleet,
    get_error_message,
    get_rest_api_version,
    one_object_name,
)

CONTEXT_API_VERSION = "2.17"
SERVER_API_VERSION = "2.20"
RESERVED_HOST = "s3.amazonaws.com"
ARRAY_DEFAULT_SERVER = "_array_server"
WILDCARD_SERVER = "*"
# Everpure support guidance for Purity//FB. Every request this module sends
# is built so that the rule holds before, between and after the requests.
ATTACH_RULE = "A virtual host must stay attached to at least one object store server"


def _context_kwargs(module, api_version):
    """Return context_names kwargs when a fleet context applies."""
    if (
        LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
        and module.params["context"]
    ):
        return {"context_names": [module.params["context"]]}
    return {}


def _realm_of(name):
    """Return the realm of a realm::name name, empty for an array-level name."""
    return name.rpartition("::")[0]


def _same_realm(first, second):
    """Tell whether two names are in the same realm, or both in none.

    The array matches names without regard to case and to white space
    around them.
    """
    return _realm_of(first).strip().lower() == _realm_of(second).strip().lower()


def _same_name(first, second):
    """Tell whether two names are the same name on the array.

    The array matches a name without regard to case and to white space
    around it.
    """
    return first.strip().lower() == second.strip().lower()


def _absent_unless_one_host(module):
    """End a delete of a virtual host that no virtual host can be.

    No virtual host and no realm has a name that is empty or that holds a
    comma, a * or a control character, so a virtual host of such a name
    does not exist and there is nothing to delete. The same holds for the
    realm and for the host of a name given as realm::host: the name as a
    whole can pass although one of the two is empty. Nothing is read for
    this, so the task ends with a warning before the array is contacted,
    in check mode too. A task that does not delete is left to
    _single_name().
    """
    absent_unless_one_object_name(module, ["name"])
    realm, separator, host = module.params["name"].rpartition("::")
    if separator:
        absent_unless_one_object_name(
            module, {"realm of name": realm, "virtual host of name": host}
        )


def _single_name(module, option):
    """Refuse a name that the array does not read as the name of one host.

    In a request the array reads * in a name as a pattern and a comma as a
    separator of names, so such a name reaches virtual hosts that only match
    it, or several at once. This module manages the one virtual host that
    has the name given, so the name is refused before anything is read.
    """
    value = module.params[option]
    if value and ("*" in value or "," in value):
        module.fail_json(
            msg="{0} must be the name of one Object Store Virtual Host: in {1} "
            "the array reads * as a pattern and a comma as a separator of "
            "names.".format(option, value)
        )


def _pick(items, name):
    """Return the virtual host called name from the answer to a look-up.

    Only a virtual host that has the name asked for is taken, never one the
    array returned because it matches that name in some other way.
    """
    for item in items:
        if _same_name(str(getattr(item, "name", "")), name):
            return item
    return None


def _check_scope(module):
    """Refuse a new name or a server outside the scope of the virtual host.

    A virtual host is in a realm when it is named realm::host. The array
    does not move it into or out of a realm with a rename ("Realm can't be
    changed with rename.") and attaches only servers of its own scope
    ("Realms for Virtual host (...) and Server (...) don't match"). Both
    are settled here from the task alone, before anything is read or
    written, so check mode agrees with a real run, no option is applied
    before another one is refused, and the look-up of a rename that was
    already done cannot find a namesake in another scope. A bare new name
    for a virtual host in a realm is a name in that realm: it is completed
    with the realm of name here, so every later step works with the
    qualified name. Nothing else is completed with a realm: not name, not
    a server, and not a new name that is blank. A bare new name that starts
    with a colon is refused as it was given: completed with the realm it
    would read as a name in another realm. The wildcard is not a server
    object and is left to the array, an empty name to _validate_servers.
    """
    name = module.params["name"]
    realm = _realm_of(name)
    rename = module.params["rename"]
    if rename and realm.strip() and "::" not in rename and rename.strip():
        if rename.strip().startswith(":"):
            module.fail_json(
                msg="Cannot rename Object Store Virtual Host {0} to {1}: a new "
                "name given without a realm cannot start with a colon.".format(
                    name, rename
                )
            )
        rename = "{0}::{1}".format(realm.strip(), rename.strip())
        module.params["rename"] = rename
    if rename and not _same_realm(name, rename):
        if realm:
            hint = "Give the new name as {0}::<name> or without a realm".format(realm)
        else:
            hint = "Give the new name without a realm"
        module.fail_json(
            msg="Cannot rename Object Store Virtual Host {0} to {1}: a rename "
            "cannot move a virtual host into or out of a realm. {2}.".format(
                name, rename, hint
            )
        )
    for srv in module.params["servers"] or []:
        if srv == WILDCARD_SERVER or not str(srv).strip() or _same_realm(name, srv):
            continue
        if realm:
            reason = (
                "a virtual host in realm {0} can only be attached to servers "
                "of that realm, named {0}::<server>".format(realm)
            )
        else:
            reason = (
                "an array-scoped virtual host can only be attached to servers "
                "outside of any realm"
            )
        module.fail_json(
            msg="Server {0} cannot be attached to Object Store Virtual Host "
            "{1}: {2}.".format(srv, name, reason)
        )


def _new_name(vhost, rename):
    """Return the new name with its realm spelled as the array reports it.

    The array matches names without regard to case, but refuses a new name
    whose realm is not spelled as the array stores it ("Realm can't be
    changed with rename."). _check_scope has already settled that the realm
    is the same one.
    """
    realm = _realm_of(vhost.name)
    if realm:
        return "{0}::{1}".format(realm, rename.rpartition("::")[2])
    return rename


def _find_host(module, blade, name, ctx):
    """Return the virtual host called name, or None when the array has none.

    The array answers the look-up of a name it does not have with an error
    ("Virtual host does not exist."), so only that answer reads as None.
    Any other answer fails the task with the array's message. Read as
    "absent" it would let state=absent report that there is nothing to
    delete, or state=present send a create for a virtual host that exists.
    An answer that holds only virtual hosts of another name fails the task
    as well: none of them is the virtual host the task names. A context
    that names no array of the fleet is reported as that.
    """
    res = blade.get_object_store_virtual_hosts(names=[name], **ctx)
    if res.status_code == 200:
        items = list(res.items)
        vhost = _pick(items, name)
        if vhost is None and items:
            module.fail_json(
                msg="Failed to read Object Store Virtual Host {0}: the array "
                "answered with {1}, which does not have that name. Give the "
                "name of one virtual host.".format(
                    name,
                    ", ".join(str(getattr(item, "name", "")) for item in items[:5]),
                )
            )
        return vhost
    error = get_error_message(res)
    if "does not exist" in str(error).lower():
        return None
    if ctx:
        not_in_fleet = context_not_in_fleet(res, module.params["context"])
        if not_in_fleet:
            module.fail_json(msg=not_in_fleet)
    module.fail_json(
        msg="Failed to read Object Store Virtual Host {0}. Error: {1}".format(
            name, error
        )
    )


def _get_host(blade, name, ctx):
    """Return the virtual host object for name, or None when it cannot be
    read.

    Used for the reads between and after the requests of a task, where a
    virtual host that cannot be read is handled by the caller.
    """
    res = blade.get_object_store_virtual_hosts(names=[name], **ctx)
    if res.status_code == 200:
        return _pick(list(res.items), name)
    return None


def _patch_host(module, blade, body, ctx, what):
    """PATCH the virtual host and fail with the array error on a non-200."""
    res = blade.patch_object_store_virtual_hosts(
        names=[module.params["name"]], object_store_virtual_host=body, **ctx
    )
    if res.status_code != 200:
        module.fail_json(
            msg="Failed to {0} for Object Store Virtual Host {1}. Error: {2}".format(
                what, module.params["name"], get_error_message(res)
            )
        )


def _server_names(vhost):
    """Return the names of the servers attached to a virtual host as a set.

    A virtual host that reports no attached servers, or no attached_servers
    attribute at all, gives an empty set.
    """
    attached = getattr(vhost, "attached_servers", None) or []
    return set(
        srv_name
        for srv_name in (getattr(srv, "name", None) for srv in attached)
        if srv_name
    )


def _references(servers):
    """Return the server names as a list of references for a request body."""
    return [Reference(name=srv) for srv in servers]


def _unique(servers):
    """Return the server names once each, in the order given.

    Server names are not case sensitive on the array, so names that differ
    only in case are the same server.
    """
    seen = set()
    unique = []
    for srv in servers:
        if srv.lower() not in seen:
            seen.add(srv.lower())
            unique.append(srv)
    return unique


def _validate_servers(module):
    """Refuse a servers list that names no server."""
    servers = module.params["servers"]
    if servers is None:
        return
    if not servers:
        module.fail_json(
            msg="servers cannot be an empty list for Object Store Virtual Host "
            "{0}. {1}: list the servers that should stay attached, or use "
            "state=absent to remove the virtual host.".format(
                module.params["name"], ATTACH_RULE
            )
        )
    if [srv for srv in servers if not str(srv).strip()]:
        module.fail_json(
            msg="servers cannot contain an empty server name for Object Store "
            "Virtual Host {0}. {1}.".format(module.params["name"], ATTACH_RULE)
        )


def _require_servers(module, blade, servers, ctx):
    """Fail unless every server named for a new virtual host exists.

    A virtual host is only created with servers the array is known to have,
    so the create request cannot end with nothing attached because a name
    did not resolve. The wildcard is not a server object and is left to the
    array.
    """
    names = [srv for srv in servers if srv != WILDCARD_SERVER]
    if not names:
        return
    res = blade.get_servers(names=names, **ctx)
    if res.status_code != 200:
        module.fail_json(
            msg="Object Store Virtual Host {0} was not created: servers {1} "
            "could not all be found. Error: {2}".format(
                module.params["name"], ", ".join(names), get_error_message(res)
            )
        )
    # By name, not by number: the array reads a comma in a name as a
    # separator of names, so one entry can be answered with several servers
    # although no server has that name.
    found = set(str(getattr(item, "name", "")).strip().lower() for item in res.items)
    if [srv for srv in names if srv.strip().lower() not in found]:
        module.fail_json(
            msg="Object Store Virtual Host {0} was not created: servers {1} "
            "could not all be found.".format(module.params["name"], ", ".join(names))
        )


def _check_servers_to_attach(module, blade, servers, ctx):
    """Warn in check mode about a server that would be attached to an
    existing virtual host and that the array does not have.

    The array refuses to attach a server that does not exist. A real run
    gets that answer from the request that attaches it; check mode sends
    nothing, so it looks each server up. A server that is missing can be
    one that an earlier task of the play creates, which check mode did not
    create either, so the task goes on and reports the change with a
    warning. An entry that cannot be the name of one server, such as one
    with a comma, is not looked up: the array would read it as a list of
    names or as a pattern. A look-up that the array refuses says nothing
    about the server; the warning gives the answer of the array. The
    wildcard is not a server object and is left to the array.
    """
    name = module.params["name"]
    for srv in servers:
        if srv == WILDCARD_SERVER:
            continue
        server = one_object_name(srv)
        if server is None:
            module.warn(
                "Server {0}, which would be attached to Object Store Virtual "
                "Host {1}, is not the name of one server and was not looked "
                "up. A real run leaves it to the array.".format(srv, name)
            )
            continue
        res = blade.get_servers(names=[server], **ctx)
        if res.status_code == 200 and list(res.items):
            continue
        error = ""
        if res.status_code != 200:
            error = get_error_message(res)
        if error and "does not exist" not in str(error).lower():
            module.warn(
                "Server {0}, which would be attached to Object Store Virtual "
                "Host {1}, could not be looked up. Error: {2}".format(srv, name, error)
            )
            continue
        module.warn(
            "Server {0}, which would be attached to Object Store Virtual Host "
            "{1}, does not exist. A real run fails unless the server is "
            "created first.".format(srv, name)
        )


def _default_server(module, blade, ctx):
    """Return the server a new virtual host is attached to when servers is
    not given, and fail when there is none.

    The array attaches its default object store server to a virtual host
    created without attached servers, and attaches nothing when no default
    is configured. The module therefore resolves the default itself and
    names it in the create request: _array_server for an array-scoped
    virtual host, the default object store server of the realm for a
    realm-scoped one.
    """
    name = module.params["name"]
    if "::" in name:
        realm = name.rsplit("::", 1)[0]
        res = blade.get_realms_defaults(realm_names=[realm], **ctx)
        if res.status_code != 200:
            module.fail_json(
                msg="Object Store Virtual Host {0} was not created: the default "
                "object store server of realm {1} could not be read. Pass "
                "servers with at least one server of the realm. Error: "
                "{2}".format(name, realm, get_error_message(res))
            )
        defaults = next(iter(res.items), None)
        object_store = getattr(defaults, "object_store", None) or []
        server = None
        if object_store:
            server = getattr(getattr(object_store[0], "server", None), "name", None)
        if not server:
            module.fail_json(
                msg="Object Store Virtual Host {0} was not created: realm {1} has "
                "no default object store server, so the virtual host would have "
                "no attached server. {2}. Pass servers with at least one server "
                "of the realm, or set the default object store server of the "
                "realm first (default_object_server of purefb_realm).".format(
                    name, realm, ATTACH_RULE
                )
            )
    else:
        server = ARRAY_DEFAULT_SERVER
    res = blade.get_servers(names=[server], **ctx)
    if res.status_code != 200 or not list(res.items):
        error = ""
        if res.status_code != 200:
            error = " Error: {0}".format(get_error_message(res))
        module.fail_json(
            msg="Object Store Virtual Host {0} was not created: the default "
            "object store server {1} was not found, so the virtual host would "
            "have no attached server. {2}. Pass servers with at least one "
            "server.{3}".format(name, server, ATTACH_RULE, error)
        )
    return server


def _verify_created(module, blade, ctx):
    """Confirm a new virtual host has an attached server, else remove it.

    The create request always names at least one existing server, so this
    should never find anything wrong. If the read-back cannot confirm an
    attached server, the safest state is the one before the task: the
    virtual host was created by this task and nothing can depend on it yet,
    so it is deleted again rather than left for an attach that may never
    happen.
    """
    name = module.params["name"]
    vhost = _get_host(blade, name, ctx)
    if vhost is not None and _server_names(vhost):
        return
    res = blade.delete_object_store_virtual_hosts(names=[name], **ctx)
    if res.status_code == 200:
        module.fail_json(
            msg="Object Store Virtual Host {0} was created but an attached "
            "server could not be confirmed, so it was deleted again. "
            "{1}.".format(name, ATTACH_RULE)
        )
    module.fail_json(
        msg="Object Store Virtual Host {0} was created but an attached server "
        "could not be confirmed, and deleting it again failed. Attach a server "
        "to it or delete it. {1}. Error: {2}".format(
            name, ATTACH_RULE, get_error_message(res)
        )
    )


def _fail_create(module, blade, ctx, servers, res):
    """Fail after a create request that the array answered with an error.

    Such a request normally creates nothing, and only the error is
    reported. The virtual host is looked up once more all the same. If it
    now exists without an attached server, the servers named in the request
    are attached to it. It is not deleted: after a failed request there is
    no proof that this task created it, and attaching a server is the
    repair that is right for a virtual host of any origin.
    """
    name = module.params["name"]
    error = get_error_message(res)
    vhost = _get_host(blade, name, ctx)
    if vhost is None or _server_names(vhost):
        module.fail_json(
            msg="Failed to add Object Store Virtual Host {0}. Error: {1}".format(
                name, error
            )
        )
    res = blade.patch_object_store_virtual_hosts(
        names=[name],
        object_store_virtual_host=ObjectStoreVirtualHostPatch(
            add_attached_servers=_references(servers)
        ),
        **ctx
    )
    if res.status_code == 200:
        check = _get_host(blade, name, ctx)
        if check is not None and _server_names(check):
            module.fail_json(
                msg="Failed to add Object Store Virtual Host {0}. A virtual host "
                "of that name was found without an attached server, so {1} was "
                "attached to it. {2}. Check the virtual host and run the task "
                "again. Error: {3}".format(name, ", ".join(servers), ATTACH_RULE, error)
            )
    module.fail_json(
        msg="Failed to add Object Store Virtual Host {0}. A virtual host of that "
        "name was found without an attached server and attaching one failed. "
        "Attach a server to it or delete it. {1}. Error: {2}".format(
            name, ATTACH_RULE, error
        )
    )


def _verify_attached(module, blade, ctx, previous, wanted):
    """Confirm a virtual host still has an attached server after a change.

    The requests sent by _change_servers cannot empty the attached set, so
    this should never find anything wrong. If the virtual host nevertheless
    reports no attached server, the servers it had before the task are
    attached again, because they are known to be attachable to it, and
    failing that the requested servers. When neither list can be attached
    as a whole, for instance because one of its servers no longer exists,
    the servers are tried one at a time: one attached server is enough to
    satisfy the rule. An existing virtual host is never deleted by this
    repair: it was not created by this task, so removing it stays the
    operator's decision. The task fails in every case so that the result is
    noticed.
    """
    name = module.params["name"]
    vhost = _get_host(blade, name, ctx)
    if vhost is None:
        module.fail_json(
            msg="Object Store Virtual Host {0} could not be read back after its "
            "attached servers were changed. Check that it is attached to at "
            "least one object store server.".format(name)
        )
    if _server_names(vhost):
        return
    candidates = [sorted(previous), sorted(wanted)]
    candidates += [[srv] for srv in sorted(set(previous) | set(wanted))]
    tried = []
    for candidate in candidates:
        if not candidate or candidate in tried:
            continue
        tried.append(candidate)
        res = blade.patch_object_store_virtual_hosts(
            names=[name],
            object_store_virtual_host=ObjectStoreVirtualHostPatch(
                add_attached_servers=_references(candidate)
            ),
            **ctx
        )
        if res.status_code != 200:
            continue
        check = _get_host(blade, name, ctx)
        if check is not None and _server_names(check):
            module.fail_json(
                msg="Object Store Virtual Host {0} had no attached server after "
                "its attached servers were changed, so {1} was attached again. "
                "{2}. Check the virtual host and run the task again.".format(
                    name, ", ".join(candidate), ATTACH_RULE
                )
            )
    module.fail_json(
        msg="Object Store Virtual Host {0} has no attached server and attaching "
        "one again failed. Attach a server to it or delete it. {1}.".format(
            name, ATTACH_RULE
        )
    )


def _change_servers(module, blade, ctx, current, add, remove):
    """Attach and detach servers without ever emptying the attached set.

    New servers are attached in a first request and the others detached in
    a second one, so at least one server stays attached whatever order the
    array applies a request in and whichever request fails. Right before
    the detach the virtual host is read again, and the detach is only sent
    when a server remains attached after it. The result is then read back.
    """
    name = module.params["name"]
    if add:
        _patch_host(
            module,
            blade,
            ObjectStoreVirtualHostPatch(add_attached_servers=_references(add)),
            ctx,
            "update attached servers (attach {0})".format(", ".join(add)),
        )
    if remove:
        vhost = _get_host(blade, name, ctx)
        if vhost is None:
            module.fail_json(
                msg="Object Store Virtual Host {0} could not be read again "
                "before detaching {1}, so nothing was detached. Run the task "
                "again.".format(name, ", ".join(remove))
            )
        remove_keys = set(srv.lower() for srv in remove)
        if not [srv for srv in _server_names(vhost) if srv.lower() not in remove_keys]:
            module.fail_json(
                msg="Detaching {0} would leave Object Store Virtual Host {1} "
                "without an attached server, so nothing was detached. "
                "{2}.".format(", ".join(remove), name, ATTACH_RULE)
            )
        _patch_host(
            module,
            blade,
            ObjectStoreVirtualHostPatch(remove_attached_servers=_references(remove)),
            ctx,
            "update attached servers (detach {0})".format(", ".join(remove)),
        )
    _verify_attached(
        module, blade, ctx, current, (set(current) | set(add)) - set(remove)
    )


def delete_host(module, blade, ctx):
    """Delete Object Store Virtual Host"""
    changed = False
    if module.params["name"] == RESERVED_HOST:
        module.warn(
            "{0} is a reserved name and cannot be deleted".format(RESERVED_HOST)
        )
    else:
        changed = True
        if not module.check_mode:
            res = blade.delete_object_store_virtual_hosts(
                names=[module.params["name"]], **ctx
            )
            if res.status_code != 200:
                module.fail_json(
                    msg="Failed to delete Object Store Virtual Host {0}. Error: {1}".format(
                        module.params["name"], get_error_message(res)
                    )
                )
    module.exit_json(changed=changed)


def add_host(module, blade, api_version, ctx):
    """Add Object Store Virtual Host"""
    changed = True
    name = module.params["name"]
    hostname = module.params["hostname"]
    servers = module.params["servers"]
    if LooseVersion(SERVER_API_VERSION) > LooseVersion(api_version):
        # Before REST 2.20 a virtual host has no attached servers: the name
        # is the hostname and nothing else can be sent.
        if not module.check_mode:
            res = blade.post_object_store_virtual_hosts(names=[name], **ctx)
            if res.status_code != 200:
                module.fail_json(
                    msg="Failed to add Object Store Virtual Host {0}. Error: {1}".format(
                        name, get_error_message(res)
                    )
                )
        module.exit_json(changed=changed)

    # The create request always names the servers to attach, so the result
    # never depends on a default the array may not have. Every refusal
    # below happens before the request, in check mode as well.
    _validate_servers(module)
    if hostname is None and _realm_of(name):
        module.fail_json(
            msg="Object Store Virtual Host {0} was not created: the array "
            "requires hostname for a virtual host in a realm.".format(name)
        )
    if servers is None:
        servers = [_default_server(module, blade, ctx)]
    else:
        servers = _unique(servers)
        _require_servers(module, blade, servers, ctx)
    if not servers:
        # Not reachable: the last check before the request is built.
        module.fail_json(
            msg="Object Store Virtual Host {0} was not created. {1}.".format(
                name, ATTACH_RULE
            )
        )
    if not module.check_mode:
        body = {"attached_servers": _references(servers)}
        if hostname is not None:
            body["hostname"] = hostname
        res = blade.post_object_store_virtual_hosts(
            names=[name],
            object_store_virtual_host=ObjectStoreVirtualHost(**body),
            **ctx
        )
        if res.status_code != 200:
            _fail_create(module, blade, ctx, servers, res)
        _verify_created(module, blade, ctx)
    module.exit_json(changed=changed)


def update_host(module, blade, vhost, api_version, ctx):
    """Modify attached servers, hostname and name of an existing virtual host"""
    changed = False
    name = module.params["name"]
    hostname = module.params["hostname"]
    servers = module.params["servers"]
    rename = module.params["rename"]
    # Before REST 2.20 the name is the hostname
    current_hostname = getattr(vhost, "hostname", None) or vhost.name
    current_servers = _server_names(vhost)
    # Names are not case sensitive on the array: a new name that differs
    # from the current one only in case is the same name, not a rename.
    new_name = bool(rename and not _same_name(rename, name))

    if name == RESERVED_HOST:
        if (
            (hostname is not None and hostname != current_hostname)
            or (servers is not None and set(servers) != current_servers)
            or new_name
        ):
            module.warn(
                "{0} is a reserved name and cannot be modified".format(RESERVED_HOST)
            )
        module.exit_json(changed=False)

    new_hostname = hostname is not None and hostname != current_hostname
    add = []
    remove = []
    # Attached servers exist from REST 2.20; before it there is nothing to
    # guard and none of hostname, servers and rename can be given.
    if LooseVersion(SERVER_API_VERSION) <= LooseVersion(api_version):
        _validate_servers(module)
        if WILDCARD_SERVER in current_servers:
            if servers is not None:
                # The wildcard pseudo-server is not attachable or detachable
                module.warn(
                    "Object Store Virtual Host {0} is attached to all servers (*); "
                    "attached servers are not managed".format(name)
                )
        else:
            if servers is not None:
                # Attaching an already attached server, or detaching one
                # that is not attached, is rejected by the array, so only
                # the exact delta is sent. attached_servers (full replace)
                # must never be combined with the add/remove lists. Server
                # names are not case sensitive on the array: a name that
                # differs only in case is the attached server, not a new
                # one, and must not be attached and then detached. The same
                # holds for a name given with white space around it.
                wanted = _unique(servers)
                current_keys = set(srv.strip().lower() for srv in current_servers)
                wanted_keys = set(srv.strip().lower() for srv in wanted)
                add = sorted(
                    srv for srv in wanted if srv.strip().lower() not in current_keys
                )
                remove = sorted(
                    srv
                    for srv in current_servers
                    if srv.strip().lower() not in wanted_keys
                )
            # Every refusal happens here, before any request and in check
            # mode as well.
            if not current_servers and not add:
                if new_hostname or new_name:
                    module.fail_json(
                        msg="Object Store Virtual Host {0} has no attached server "
                        "and is not modified until one is attached. {1}: name a "
                        "server to attach with servers, or use state=absent to "
                        "remove the virtual host.".format(name, ATTACH_RULE)
                    )
                module.warn(
                    "Object Store Virtual Host {0} has no attached server. {1}: "
                    "name a server to attach with servers, or use state=absent "
                    "to remove the virtual host.".format(name, ATTACH_RULE)
                )
            elif not (current_servers | set(add)) - set(remove):
                module.fail_json(
                    msg="Detaching {0} would leave Object Store Virtual Host {1} "
                    "without an attached server. {2}: list the servers that "
                    "should stay attached, or use state=absent to remove the "
                    "virtual host.".format(", ".join(remove), name, ATTACH_RULE)
                )

    # Servers first, so that no later request is sent for a virtual host
    # that has no attached server.
    if add or remove:
        changed = True
        if module.check_mode:
            _check_servers_to_attach(module, blade, add, ctx)
        else:
            _change_servers(module, blade, ctx, current_servers, add, remove)

    if new_hostname:
        changed = True
        if not module.check_mode:
            _patch_host(
                module,
                blade,
                ObjectStoreVirtualHostPatch(hostname=hostname),
                ctx,
                "set hostname",
            )

    if new_name:
        changed = True
        if not module.check_mode:
            target = _new_name(vhost, rename)
            _patch_host(
                module,
                blade,
                ObjectStoreVirtualHostPatch(name=target),
                ctx,
                "rename to {0}".format(target),
            )

    module.exit_json(changed=changed)


def main():
    argument_spec = purefb_argument_spec()
    argument_spec.update(
        dict(
            state=dict(type="str", default="present", choices=["absent", "present"]),
            name=dict(type="str", required=True),
            hostname=dict(type="str"),
            servers=dict(type="list", elements="str"),
            rename=dict(type="str"),
            context=dict(type="str", default=""),
        )
    )

    module = AnsibleModule(argument_spec, supports_check_mode=True)

    if not HAS_PYPURECLIENT:
        module.fail_json(msg="py-pure-client sdk is required for this module")

    state = module.params["state"]
    # A delete of a name that no virtual host can have has nothing to
    # delete. That is settled before the array is contacted.
    _absent_unless_one_host(module)
    blade = get_system(module)
    api_version = get_rest_api_version(blade)
    # Below the REST version of the context no request carries it, so a
    # context that names another array fails the task here, for every state
    # and before anything is read or written.
    fail_if_context_without_fleet(module, blade, api_version, CONTEXT_API_VERSION)
    # A delete uses none of hostname, servers and rename, so only a task
    # that creates or changes is held to them. One delete keeps the refusal:
    # a delete with a context on an array before REST 2.17, which takes no
    # context. A context that gets here names that array itself.
    context_not_sent = bool(module.params["context"]) and LooseVersion(
        CONTEXT_API_VERSION
    ) > LooseVersion(api_version)
    if (
        (state == "present" or context_not_sent)
        and LooseVersion(SERVER_API_VERSION) > LooseVersion(api_version)
        and (
            module.params["hostname"] is not None
            or module.params["servers"] is not None
            or module.params["rename"]
        )
    ):
        module.fail_json(
            msg="hostname, servers and rename require FlashBlade REST {0} "
            "(Purity//FB 4.6.3) or higher".format(SERVER_API_VERSION)
        )
    if (
        LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
        and not module.params["context"]
    ):
        # If no context is provided set the context to the local array name
        fleet_res = blade.get_fleets()
        if fleet_res.status_code == 200 and list(fleet_res.items):
            arrays_res = blade.get_arrays()
            if arrays_res.status_code != 200:
                module.fail_json(
                    msg="Failed to read the name of the array for the fleet "
                    "context. Error: {0}".format(get_error_message(arrays_res))
                )
            module.params["context"] = list(arrays_res.items)[0].name
    ctx = _context_kwargs(module, api_version)
    name = module.params["name"]
    rename = module.params["rename"]

    # Whatever the state, the task names one virtual host. A delete of a
    # name that is none has ended above, without a change.
    _single_name(module, "name")
    # A delete renames and attaches nothing, and the reserved host is never
    # modified and keeps its own handling.
    managed = state == "present" and not _same_name(name, RESERVED_HOST)
    if managed:
        _single_name(module, "rename")
        _check_scope(module)
        # A bare new name for a virtual host in a realm is now qualified.
        rename = module.params["rename"]
    vhost = _find_host(module, blade, name, ctx)
    if managed and rename and not _same_name(rename, name):
        # _check_scope has settled that the new name is in the scope of the
        # old one, so a host found here is never a namesake in another realm.
        renamed = _find_host(module, blade, rename, ctx)
        if renamed is not None:
            if vhost is not None:
                module.fail_json(
                    msg="Cannot rename Object Store Virtual Host {0} to {1}: a "
                    "virtual host called {1} already exists.".format(name, rename)
                )
            # The rename already happened on an earlier run: manage the host
            # under its new name and treat the rename as done, so a repeated
            # rename task still converges.
            module.params["name"] = rename
            module.params["rename"] = None
            vhost = renamed
    if vhost is not None and getattr(vhost, "name", None):
        # The array finds a virtual host whatever the letter case of the
        # name, but only changes or deletes one that is addressed by the name
        # as it is stored ("Object changed during processing." otherwise).
        module.params["name"] = vhost.name
    if vhost and state == "absent":
        delete_host(module, blade, ctx)
    elif not vhost and state == "present":
        if managed and rename and not _same_name(rename, name):
            # Neither name exists, so there is nothing to rename: the
            # virtual host is created with its new name, where the next run
            # finds it. A new array-scoped virtual host without a hostname
            # gets its own name as hostname from the array. Here that would
            # be the new name, so name is sent as the hostname: a virtual
            # host that is created as name and then renamed keeps name as
            # its hostname as well.
            if module.params["hostname"] is None and not _realm_of(name):
                module.params["hostname"] = name.strip()
            module.params["name"] = rename
            module.params["rename"] = None
        # The array decides how many virtual hosts it holds; its refusal is
        # reported by add_host.
        add_host(module, blade, api_version, ctx)
    elif vhost and state == "present":
        update_host(module, blade, vhost, api_version, ctx)

    module.exit_json(changed=False)


if __name__ == "__main__":
    main()
