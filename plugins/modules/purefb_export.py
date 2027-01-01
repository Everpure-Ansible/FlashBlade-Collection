#!/usr/bin/python
# -*- coding: utf-8 -*-

# (c) 2026, Simon Dodsley (simon@everpuredata.com)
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
module: purefb_export
version_added: "1.25.0"
short_description:  Manage filesystem exports on Everpure FlashBlade
description:
    - This module manages filesystem exports on Everpure FlashBlade.
    - An export is in the realm of its file system and of its server, which
      must be the same realm. For a file system in a realm give both as
      C(realm::name). The export name itself is never realm-qualified.
    - A realm-scoped administrator must use the realm-qualified name; a bare
      name is not placed in, or resolved to, the administrator's realm.
    - A file system has one export of each protocol on a server. A file
      system created with its default exports has them on the default
      server, under the name of the file system.
    - I(state=absent) reports no change for an export that is not there,
      also when its file system or its server does not exist or when the
      names of the task cannot be the names of an export, a file system and
      a server. A I(name), I(filesystem) or I(server) that is empty or holds
      a comma or a C(*) ends such a task with a warning. I(rename) and the
      policies are not used.
    - Exports require FlashBlade REST API version 2.16 or later.
      I(state=present) fails on an older array. I(state=absent) reports no
      change there, because such an array has no exports.
author: Everpure Ansible Team (@sdodsley) <pure-ansible-team@everpuredata.com>
options:
  name:
    description:
      - Export Name.
      - The export name is never realm-qualified. The realm of an export
        is that of I(filesystem) and I(server).
      - With I(state=present) the module fails, in check mode as well, when
        the file system already has an export of I(type) with another name
        on I(server). Use I(rename) to change the name of that export.
      - With I(state=present) the module fails, in check mode as well, when
        the export of another file system has the name for I(type) on
        I(server).
    required: true
    type: str
  server:
    description:
      - Name of server to assign export to
      - Required for a file system in a realm, a server of the same realm,
        C(realm::server). The default server is not in a realm.
      - With I(state=present) the module fails, in check mode as well, when
        I(filesystem) and I(server) are not in the same realm or not both
        outside of any realm.
    type: str
    default: "_array_server"
  filesystem:
    description:
      - Filesystem to create the export for.
      - For a file system in a realm use C(realm::name).
    required: true
    type: str
  state:
    description:
      - Create, delete or modifies a filesystem export.
    required: false
    default: present
    type: str
    choices: [ "present", "absent" ]
  type:
    description:
      - Type of filesystem export
    type: str
    choices: [ "NFS", "SMB" ]
    default: NFS
  export_policy:
    description:
    - Name of NFS export policy to assign to the export
    - Required to create an NFS export.
    - For an export in a realm use a policy of the same realm,
      C(realm::policy).
    - With I(state=present) the module fails, in check mode as well, when
      the policy is named with a realm, C(realm::policy), that is not the
      realm of the export.
    type: str
  share_policy:
    description:
    - Name of SMB share policy to assign to the export
    - A new SMB export gets C(_smb_share_allow_everyone) when this is not set.
    - For an export in a realm use a policy of the same realm,
      C(realm::policy), or a built-in policy.
    - With I(state=present) the module fails, in check mode as well, when
      the policy is named with a realm, C(realm::policy), that is not the
      realm of the export.
    type: str
  client_policy:
    description:
    - Name of SMB client policy to assign to the export
    - A new SMB export gets C(_smb_client_allow_everyone) when this is not set.
    - For an export in a realm use a policy of the same realm,
      C(realm::policy), or a built-in policy.
    - With I(state=present) the module fails, in check mode as well, when
      the policy is named with a realm, C(realm::policy), that is not the
      realm of the export.
    type: str
  rename:
    description:
      - New name for export
      - Never realm-qualified.
      - If the export I(name) no longer exists and the file system has an
        export with the new name on I(server), the rename is taken as
        already applied and nothing is changed. The task fails when neither
        export exists.
      - The module fails, in check mode as well, when the export of another
        file system has the new name for I(type) on I(server).
      - With I(state=present) the module fails, in check mode as well, when
        the new name is I(name) in another letter case. The array matches
        export names without regard to case and does not rename an export
        to the name it has.
    type: str
  context:
    description:
    - Name of fleet member on which to perform the operation.
    - The export and its file system, server and policies are read on that
      fleet member, and the export is created, changed and removed there.
    - This requires the array receiving the request is a member of a fleet
      and the context name to be a member of the same fleet. The task fails
      for an array that is not in the fleet.
    - An array on a Purity//FB version without fleets (REST API below 2.17)
      is in no fleet. There the task fails, unless the context is the name
      of that array itself.
    type: str
    default: ""
extends_documentation_fragment:
    - everpure.flashblade.everpure.fb
"""

EXAMPLES = """
- name: Create new filesystem NFS export foo for filesystem bar
  everpure.flashblade.purefb_export:
    name: foo
    filesystem: bar
    export_policy: acme_1
    state: present
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Create new filesystem NFS export foo for filesystem bar on server test
  everpure.flashblade.purefb_export:
    name: foo
    server: test
    filesystem: bar
    export_policy: acme_1
    state: present
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Create new filesystem SMB export foo for filesystem bar
  everpure.flashblade.purefb_export:
    name: foo
    filesystem: bar
    type: SMB
    state: present
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Create NFS export foo for file system bar of realm tenant1
  everpure.flashblade.purefb_export:
    name: foo
    server: tenant1::test
    filesystem: tenant1::bar
    export_policy: tenant1::acme_1
    state: present
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Delete filesystem export foo on server test
  everpure.flashblade.purefb_export:
    name: foo
    server: test
    filesystem: bar
    state: absent
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

# A file system has one export of each protocol on a server. The exports that
# file system bar got when it was created are on the default server and are
# named bar, so its policies are set on the export of that name.
- name: Attach NFS export policy to filesystem bar (replaces purefb_fs export_policy)
  everpure.flashblade.purefb_export:
    name: bar
    filesystem: bar
    type: NFS
    export_policy: nfs_pol1
    state: present
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Attach SMB share policy to filesystem bar (replaces purefb_fs share_policy)
  everpure.flashblade.purefb_export:
    name: bar
    filesystem: bar
    type: SMB
    share_policy: smb_share_pol1
    state: present
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Attach SMB client policy to filesystem bar (replaces purefb_fs client_policy)
  everpure.flashblade.purefb_export:
    name: bar
    filesystem: bar
    type: SMB
    client_policy: smb_client_pol1
    state: present
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641
"""

RETURN = """
"""

HAS_PYPURECLIENT = True
try:
    from pypureclient.flashblade import (
        FileSystemExport,
        FileSystemExportPost,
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
    local_array_name,
    one_object_name,
)

# Exports and servers arrived with REST 2.16, the fleet context with 2.17.
EXPORT_API_VERSION = "2.16"
MIN_API_VERSION = "2.17"
ARRAY_SERVER = "_array_server"
# option: (what the array calls the policy, the SDK method that reads it)
POLICY_READS = {
    "export_policy": ("NFS export", "get_nfs_export_policies"),
    "client_policy": ("SMB client", "get_smb_client_policies"),
    "share_policy": ("SMB share", "get_smb_share_policies"),
}
# what the array reads in a name that makes it more than the name of one object
NOT_ONE_NAME = (
    (",", "a comma separates the names of a list"),
    ("*", "an asterisk makes the name a pattern that several names can match"),
)


def _context_kwargs(module):
    """Return context_names kwargs only when a context is set.

    A standalone array is "not in a fleet" and rejects fleet context, so
    only send context_names when a context has actually been provided.
    """
    if module.params["context"]:
        return {"context_names": [module.params["context"]]}
    return {}


def _realm_of(name):
    """Return the realm of a realm::name name, empty for an array-level name."""
    return (name or "").rpartition("::")[0]


def _same_name(first, second):
    """Compare two names as the array matches them, without regard to case."""
    return (first or "").lower() == (second or "").lower()


def _does_not_exist(error):
    """Tell the array's answer for a missing object from any other failure."""
    return "does not exist" in str(error).lower()


def _check_one_name(module, option):
    """Fail on a name that the array reads as more than one name."""
    kinds = {"filesystem": "file system", "server": "server"}
    value = module.params[option] or ""
    for character, meaning in NOT_ONE_NAME:
        if character in value:
            module.fail_json(
                msg="{0} {1} is not valid: {2}, and an export has one {3}.".format(
                    option,
                    value,
                    meaning,
                    kinds.get(option) or POLICY_READS[option][0] + " policy",
                )
            )


def _check_names(module):
    """Fail on names that cannot address an export, before any request.

    An export is in the realm of its file system and of its server, and the
    array creates one only where both are in the same realm or both outside
    of any realm. A task that mixes the scopes, for instance a file system in
    a realm with the default server, names an export that cannot exist. It is
    refused for state=present, in check mode as well, instead of reporting a
    change the array refuses. The export name itself carries no realm.
    state=absent does not come here: an export that cannot exist is absent,
    and the array is asked for the export as the task names it.

    The file system and the server of an export are one object each. The
    array reads a comma as the separator of a list of names and an asterisk
    as a pattern, so a name that holds one passes a lookup when the names in
    it, or a name that fits it, exist, although it is not the name of one
    object. An empty name addresses nothing.
    """
    for option in ("name", "filesystem", "server"):
        if not (module.params[option] or "").strip():
            module.fail_json(msg="{0} cannot be empty.".format(option))
    for option in ("filesystem", "server"):
        _check_one_name(module, option)
    for option in ("name", "rename"):
        value = module.params[option]
        if value and "::" in value:
            module.fail_json(
                msg=(
                    "{0} {1} is not valid: an export name is never "
                    "realm-qualified. An export is in the realm of its file "
                    "system and server."
                ).format(option, value)
            )
    filesystem = module.params["filesystem"]
    server = module.params["server"]
    fs_realm = _realm_of(filesystem)
    server_realm = _realm_of(server)
    if _same_name(fs_realm, server_realm):
        return
    scopes = [
        "in realm {0}".format(realm) if realm else "not in a realm"
        for realm in (fs_realm, server_realm)
    ]
    msg = (
        "File system {0} is {1} and server {2} is {3}. The file system and "
        "the server of an export must be in the same realm, or both outside "
        "of any realm."
    ).format(filesystem, scopes[0], server, scopes[1])
    if fs_realm and server == ARRAY_SERVER:
        msg += (
            " Set server to a server of realm {0}, named {0}::<server>: the "
            "default server is not in a realm."
        ).format(fs_realm)
    module.fail_json(msg=msg)


def _check_rename(module):
    """Fail on a new name that is the name of the export in another letter case.

    The array matches export names without regard to case, so such a new
    name is the name the export has, and the array refuses the rename
    ("Export Name already exists"). Called for state=present only, before
    any request, so check mode does not report a rename the array refuses.
    A new name spelled as the name is no rename.
    """
    name = module.params["name"]
    rename = module.params["rename"]
    if rename and rename != name and _same_name(rename, name):
        module.fail_json(
            msg=(
                "rename {0} is not valid: it is the name of the export, {1}, "
                "in another letter case. The array matches export names "
                "without regard to case and does not rename an export to "
                "the name it has."
            ).format(rename, name)
        )


def _usable_policies(module):
    """Say how a policy that the export of the task can use is named."""
    realm = _realm_of(module.params["filesystem"])
    if not realm:
        return (
            "The export is not in a realm: use a policy that is not in a "
            "realm either."
        )
    built_in = ", or a built-in policy" if module.params["type"] == "SMB" else ""
    return (
        "The export is in realm {0}: use a policy of that realm, named "
        "{0}::<policy>{1}."
    ).format(realm, built_in)


def _check_policies(module):
    """Fail on a policy name that the export of the task cannot use.

    Called for state=present only, before any request: state=absent does
    not use the policies of the task, so a policy it still carries does not
    stop the removal of the export.

    Each policy of an export is one object: a name that holds a comma or
    an asterisk, which the array reads as a list of names or as a pattern,
    passes a lookup although it is not the name of one policy.

    A policy named realm::policy is a policy of that realm, and the array
    lets it serve only the exports of that realm. Where the realm is not
    the realm of the file system and the server, the task is refused from
    the names alone, in check mode as well, instead of reporting a change
    the array refuses. A policy named without a realm is left to the array,
    because the built-in policies are named that way and serve the exports
    of every realm. The array ignores blanks around a name.
    """
    realm = _realm_of(module.params["filesystem"]).strip()
    if module.params["type"] == "NFS":
        options = ["export_policy"]
    else:
        options = ["client_policy", "share_policy"]
    for option in options:
        _check_one_name(module, option)
    for option in options:
        policy = module.params[option]
        policy_realm = _realm_of(policy).strip()
        if not policy_realm or _same_name(policy_realm, realm):
            continue
        module.fail_json(
            msg="{0} {1} is a policy of realm {2}. {3}".format(
                option, policy, policy_realm, _usable_policies(module)
            )
        )


def _check_server(module, blade):
    """Fail unless the server of the export exists.

    The array answers a name it does not find with an error or with an empty
    list, depending on its version. The server is looked up where the export
    is read and written: on the fleet member that context names.
    """
    server = module.params["server"]
    res = blade.get_servers(names=[server], **_context_kwargs(module))
    if res.status_code == 200:
        if list(res.items):
            return
    else:
        not_in_fleet = context_not_in_fleet(res, module.params["context"])
        if not_in_fleet:
            module.fail_json(msg=not_in_fleet)
        error = get_error_message(res)
        if not _does_not_exist(error):
            module.fail_json(
                msg="Failed to read server {0}. Error: {1}".format(server, error)
            )
    module.fail_json(msg="Server {0} does not exist.".format(server))


def _require_file_system(module, blade):
    """Fail unless the file system to export exists.

    The array answers a name it does not find with an error or with an empty
    list, depending on who asks.
    """
    filesystem = module.params["filesystem"]
    res = blade.get_file_systems(names=[filesystem], **_context_kwargs(module))
    if res.status_code == 200:
        if list(res.items):
            return
    else:
        error = get_error_message(res)
        if not _does_not_exist(error):
            module.fail_json(
                msg="Failed to read file system {0}. Error: {1}".format(
                    filesystem, error
                )
            )
    module.fail_json(msg="File system {0} does not exist.".format(filesystem))


def _realm_policy_hint(module, policy):
    """Name the realm form of a policy that an export in a realm cannot find."""
    realm = _realm_of(module.params["filesystem"])
    if not realm or _same_name(_realm_of(policy), realm):
        return ""
    return (
        " The export is in realm {0}, where a policy of that realm is named "
        "{0}::{1}."
    ).format(realm, policy.rpartition("::")[2])


def _require_policy(module, blade, option):
    """Fail unless the policy an option names exists.

    Looked up before a change is reported, so that check mode does not
    predict a change the array refuses. A policy named in another realm
    than the export never gets here. Whether any other existing policy may
    serve the export is left to the array: the built-in policies serve
    every realm.
    """
    policy = module.params[option]
    kind, method = POLICY_READS[option]
    res = getattr(blade, method)(names=[policy], **_context_kwargs(module))
    if res.status_code == 200:
        if list(res.items):
            return
    else:
        error = get_error_message(res)
        if not _does_not_exist(error):
            module.fail_json(
                msg="Failed to read {0} policy {1}. Error: {2}".format(
                    kind, policy, error
                )
            )
    module.fail_json(
        msg="{0} policy {1} does not exist.{2}".format(
            kind, policy, _realm_policy_hint(module, policy)
        )
    )


def _refusal_hint(module, error):
    """Say which policies an export can use when the array refuses one.

    The array refuses a policy from another scope than the export. Its
    message does not say how a policy of the right scope is named.
    """
    text = str(error).lower()
    if "polic" not in text or "same realm" not in text:
        return ""
    lead = " " if text.rstrip().endswith(".") else ". "
    return lead + _usable_policies(module)


def _check_create(module, blade):
    """Fail where the array would refuse to create the export.

    Decided before the check-mode branch, so check mode fails where a real
    run does: the file system has no other export of the protocol on the
    server, no other file system has an export of that name there, an NFS
    export is created with an NFS export policy, and the file system and
    every policy the task names have to exist.
    """
    _check_only_export(module, blade)
    _check_create_name(module, blade)
    nfs = module.params["type"] == "NFS"
    if nfs and not module.params["export_policy"]:
        module.fail_json(
            msg=(
                "export_policy is required to create NFS export {0} for file "
                "system {1}."
            ).format(module.params["name"], module.params["filesystem"])
        )
    _require_file_system(module, blade)
    for option in ("export_policy",) if nfs else ("client_policy", "share_policy"):
        if module.params[option]:
            _require_policy(module, blade, option)


def _warn_fs_policy_collision(module, blade):
    """Warn when the filesystem still carries a legacy filesystem-level
    policy on the protocol being touched.

    SMB warns even when the caller omits the matching field, because
    create_export always writes both client_policy and share_policy on a
    new SMB export (defaulting to the built-in allow-everyone policies)
    and would otherwise silently shadow the legacy value.
    """
    if module.params["type"] == "NFS" and not module.params["export_policy"]:
        return
    res = blade.get_file_systems(
        names=[module.params["filesystem"]], **_context_kwargs(module)
    )
    if res.status_code != 200:
        return
    items = list(res.items)
    if not items:
        return
    fsys = items[0]

    nfs = getattr(fsys, "nfs", None)
    smb = getattr(fsys, "smb", None)
    fs_export_policy = getattr(getattr(nfs, "export_policy", None), "name", None)
    fs_share_policy = getattr(getattr(smb, "share_policy", None), "name", None)
    fs_client_policy = getattr(getattr(smb, "client_policy", None), "name", None)
    if module.params["type"] == "NFS":
        if fs_export_policy:
            module.warn(
                "Filesystem {0} still has filesystem-level "
                "nfs.export_policy={1} set. The purefb_export "
                "attachment {2} is the surface Purity treats as "
                "authoritative; migrate off purefb_fs: export_policy "
                "to avoid confusion.".format(
                    module.params["filesystem"],
                    fs_export_policy,
                    module.params["export_policy"],
                )
            )
    else:
        if fs_share_policy:
            module.warn(
                "Filesystem {0} still has filesystem-level "
                "smb.share_policy={1} set. The export-level "
                "share_policy is the surface Purity treats as "
                "authoritative and will shadow it; migrate off "
                "purefb_fs: share_policy to avoid confusion.".format(
                    module.params["filesystem"],
                    fs_share_policy,
                )
            )
        if fs_client_policy:
            module.warn(
                "Filesystem {0} still has filesystem-level "
                "smb.client_policy={1} set. The export-level "
                "client_policy is the surface Purity treats as "
                "authoritative and will shadow it; migrate off "
                "purefb_fs: client_policy to avoid confusion.".format(
                    module.params["filesystem"],
                    fs_client_policy,
                )
            )


def _filter_of(wanted):
    """Return the filter for pairs of a field and the value it has to have.

    A filter quotes each value and has no escape for a quote, so a quote
    ends the quoted text, and it reads a value in parentheses as a list of
    values. Such a value is left out of the filter and is compared in the
    module only, as every value is.
    """
    return " and ".join(
        "{0}='{1}'".format(field, value)
        for field, value in wanted
        if "'" not in value and not (value.startswith("(") and value.endswith(")"))
    )


def get_export(module, blade, name=None):
    """Return the export called I(name), the export of the task by default,
    of the file system, server and protocol of the task, or None

    The filter of the lookup matches an asterisk as a pattern, and a quote
    in a name ends the quoted text of the filter, so the answer can hold
    another export. Only the export that has the name, the file system and
    the server asked for is returned.

    A name that cannot stand in the filter is left out of it, see
    _filter_of(), and compared here only, so the export of that name is
    found if there is one and is missing if there is none.

    An array that is not in the fleet, named in context, fails the task
    for every state.
    """
    name = name or module.params["name"]
    wanted = (
        ("export_name", name),
        ("policy_type", module.params["type"]),
        ("member.name", module.params["filesystem"]),
        ("server.name", module.params["server"]),
    )
    res = blade.get_file_system_exports(
        filter=_filter_of(wanted), **_context_kwargs(module)
    )
    if res.status_code != 200:
        not_in_fleet = context_not_in_fleet(res, module.params["context"])
        if not_in_fleet:
            module.fail_json(msg=not_in_fleet)
        # an export that cannot be read is not an export that is absent
        module.fail_json(
            msg="Failed to read export {0} of file system {1}. Error: {2}".format(
                name,
                module.params["filesystem"],
                get_error_message(res),
            )
        )
    asked = [name, module.params["filesystem"], module.params["server"]]
    for item in list(res.items):
        found = [
            getattr(item, "export_name", None),
            getattr(getattr(item, "member", None), "name", None),
            getattr(getattr(item, "server", None), "name", None),
        ]
        if all(_same_name(*pair) for pair in zip(found, asked)):
            return item
    return None


def _attribute(item, path):
    """Return the attribute of an item that a dotted path names, or None."""
    for part in path.split("."):
        item = getattr(item, part, None)
    return item


def _exports_on_server(module, blade, field, value):
    """Return the exports of the protocol and the server of the task that
    have I(value) as I(field), which is C(export_name) or C(member.name)

    As in get_export, the answer to the filter can hold other exports, so
    only the exports that have the value, the protocol and the server asked
    for are returned. A value that cannot stand in the filter is left out
    of it, see _filter_of(), and compared here only.
    """
    wanted = (
        (field, value),
        ("policy_type", module.params["type"]),
        ("server.name", module.params["server"]),
    )
    res = blade.get_file_system_exports(
        filter=_filter_of(wanted), **_context_kwargs(module)
    )
    if res.status_code != 200:
        module.fail_json(
            msg="Failed to read the {0} exports on server {1}. Error: {2}".format(
                module.params["type"],
                module.params["server"],
                get_error_message(res),
            )
        )
    return [
        item
        for item in list(res.items)
        if all(_same_name(_attribute(item, path), want) for path, want in wanted)
    ]


def _check_only_export(module, blade):
    """Fail where the file system has an export of the protocol on the server.

    A file system has one export of a protocol on a server, and the array
    refuses a second one. Called when the export of the task does not
    exist, so an export found here has another name. Decided before the
    check-mode branch, so check mode does not report a create that the
    array refuses.
    """
    exports = _exports_on_server(
        module, blade, "member.name", module.params["filesystem"]
    )
    if exports:
        module.fail_json(
            msg=(
                "Cannot create {0} export {1}: file system {2} already has "
                "{0} export {3} on server {4}, and a file system has one "
                "export of a protocol on a server. To change the name of "
                "that export, give it as name and the new name as rename."
            ).format(
                module.params["type"],
                module.params["name"],
                module.params["filesystem"],
                exports[0].export_name,
                module.params["server"],
            )
        )


def _check_name_in_use(module, blade, name, action):
    """Fail where an export has the name that the export of the task is to get.

    The array names an export by its server, its protocol and its export
    name, so a name serves one export of the protocol on the server.
    I(action) says what the task asks for. The export of the task does not
    have the name: a create has no export yet, and a new name that is the
    name of the export in another letter case is refused before.
    """
    exports = _exports_on_server(module, blade, "export_name", name)
    if exports:
        module.fail_json(
            msg="Cannot {0}: file system {1} has {2} export {3} on server {4}.".format(
                action,
                exports[0].member.name,
                module.params["type"],
                exports[0].export_name,
                module.params["server"],
            )
        )


def _check_create_name(module, blade):
    """Fail where the export of another file system has the name of the task.

    Called when the file system has no export of that name, so an export
    found here is the export of another file system. Decided before the
    check-mode branch, so check mode does not report a create that cannot
    be made.
    """
    _check_name_in_use(
        module,
        blade,
        module.params["name"],
        "create {0} export {1} for file system {2}".format(
            module.params["type"],
            module.params["name"],
            module.params["filesystem"],
        ),
    )


def _check_rename_target(module, blade):
    """Fail where another export has the new name of the export.

    The new name must not be the name that the export of another file
    system has for the protocol on the server. Decided before the
    check-mode branch, so check mode does not report a rename that cannot
    be made.
    """
    _check_name_in_use(
        module,
        blade,
        module.params["rename"],
        "rename export {0} to {1}".format(
            module.params["name"], module.params["rename"]
        ),
    )


def _settle_missing_rename(module, blade):
    """End a rename task whose export does not exist.

    Settled before the check-mode branch, so check mode and a real run
    agree. Where the file system has an export of the new name on the
    server, an earlier run renamed it and nothing is left to do. Otherwise
    there is nothing to rename, and the task fails instead of reporting ok
    with nothing renamed.
    """
    if get_export(module, blade, module.params["rename"]):
        module.exit_json(changed=False)
    module.fail_json(
        msg=(
            "Cannot rename export {0} to {1}: file system {2} has no {3} "
            "export {0} on server {4}."
        ).format(
            module.params["name"],
            module.params["rename"],
            module.params["filesystem"],
            module.params["type"],
            module.params["server"],
        )
    )


def _warn_type_transition(module, blade):
    """Warn when a same-address export of the OTHER protocol exists.

    One export per protocol per filesystem is permitted, so
    both can legitimately coexist, but this almost always indicates a
    mistyped ``type:`` parameter.

    As in get_export, the answer to the filter can hold other exports, and
    a name that cannot stand in the filter is left out of it: the warning
    is given only for an export that has the name, the file system and the
    server of the task.
    """
    other_type = "SMB" if module.params["type"] == "NFS" else "NFS"
    wanted = (
        ("export_name", module.params["name"]),
        ("policy_type", other_type),
        ("member.name", module.params["filesystem"]),
        ("server.name", module.params["server"]),
    )
    res = blade.get_file_system_exports(
        filter=_filter_of(wanted), **_context_kwargs(module)
    )
    if res.status_code == 200 and [
        item
        for item in list(res.items)
        if all(_same_name(_attribute(item, path), want) for path, want in wanted)
    ]:
        module.warn(
            "A {0} export named {1} already exists on filesystem {2} "
            "server {3}. Creating a {4} export in addition rather than "
            "modifying the existing one. One FileSystemExport per protocol "
            "per filesystem is permitted. If this was "
            "not intentional, check the `type:` parameter.".format(
                other_type,
                module.params["name"],
                module.params["filesystem"],
                module.params["server"],
                module.params["type"],
            )
        )


def create_export(module, blade):
    """Create Filesystem Export"""
    changed = True
    _warn_fs_policy_collision(module, blade)
    if not module.check_mode:
        if module.params["type"] == "NFS":
            exp_obj = FileSystemExportPost(
                export_name=module.params["name"],
                server=Reference(name=module.params["server"]),
            )
            res = blade.post_file_system_exports(
                file_system_export=exp_obj,
                member_names=[module.params["filesystem"]],
                policy_names=[module.params["export_policy"]],
                **_context_kwargs(module),
            )
        else:
            if not module.params["client_policy"]:
                module.params["client_policy"] = "_smb_client_allow_everyone"
            if not module.params["share_policy"]:
                module.params["share_policy"] = "_smb_share_allow_everyone"
            exp_obj = FileSystemExportPost(
                export_name=module.params["name"],
                server=Reference(name=module.params["server"]),
                share_policy=Reference(name=module.params["share_policy"]),
            )
            res = blade.post_file_system_exports(
                file_system_export=exp_obj,
                member_names=[module.params["filesystem"]],
                policy_names=[module.params["client_policy"]],
                **_context_kwargs(module),
            )
        # Only evaluated when a request was made; in check mode there is
        # no response to inspect.
        if res.status_code != 200:
            error = get_error_message(res)
            module.fail_json(
                msg="Failed to create export {0} for {1}. Error: {2}{3}".format(
                    module.params["name"],
                    module.params["filesystem"],
                    error,
                    _refusal_hint(module, error),
                )
            )
    module.exit_json(changed=changed)


def modify_export(module, blade, export):
    """Modify Filesystem Export

    The export is changed on the array it was read from: the fleet member
    that context names.
    """
    _warn_fs_policy_collision(module, blade)
    changed_export = False
    changed_policy = False
    if module.params["rename"] and module.params["rename"] != module.params["name"]:
        _check_rename_target(module, blade)
        export_name = module.params["rename"]
        changed_export = True
    else:
        export_name = module.params["name"]
    if module.params["type"] == "NFS":
        if module.params["export_policy"] and not _same_name(
            module.params["export_policy"], export.policy.name
        ):
            _require_policy(module, blade, "export_policy")
            export_policy = module.params["export_policy"]
            changed_policy = True
        else:
            export_policy = export.policy.name
        if changed_policy or changed_export:
            if not module.check_mode:
                exp_obj = FileSystemExport()
                if changed_policy and not changed_export:
                    exp_obj = FileSystemExport(policy=Reference(name=export_policy))
                elif changed_policy and changed_export:
                    exp_obj = FileSystemExport(
                        export_name=export_name, policy=Reference(name=export_policy)
                    )
                elif not changed_policy and changed_export:
                    exp_obj = FileSystemExport(
                        export_name=export_name,
                    )
                res = blade.patch_file_system_exports(
                    names=[export.name],
                    file_system_export=exp_obj,
                    **_context_kwargs(module),
                )
                if res.status_code != 200:
                    error = get_error_message(res)
                    module.fail_json(
                        msg="Failed to update export {0}. Error: {1}{2}".format(
                            export.name, error, _refusal_hint(module, error)
                        )
                    )
    else:
        if module.params["client_policy"] and not _same_name(
            module.params["client_policy"], export.policy.name
        ):
            _require_policy(module, blade, "client_policy")
            client_policy = module.params["client_policy"]
            changed_policy = True
        else:
            client_policy = export.policy.name
        if module.params["share_policy"] and not _same_name(
            module.params["share_policy"], export.share_policy.name
        ):
            _require_policy(module, blade, "share_policy")
            share_policy = module.params["share_policy"]
            changed_policy = True
        else:
            share_policy = export.share_policy.name
        if changed_policy or changed_export:
            if not module.check_mode:
                exp_obj = FileSystemExport()
                if changed_policy and not changed_export:
                    exp_obj = FileSystemExport(
                        share_policy=Reference(name=share_policy),
                        policy=Reference(name=client_policy),
                    )
                elif changed_policy and changed_export:
                    exp_obj = FileSystemExport(
                        export_name=export_name,
                        share_policy=Reference(name=share_policy),
                        policy=Reference(name=client_policy),
                    )
                elif not changed_policy and changed_export:
                    exp_obj = FileSystemExport(
                        export_name=export_name,
                    )
                res = blade.patch_file_system_exports(
                    names=[export.name],
                    file_system_export=exp_obj,
                    **_context_kwargs(module),
                )
                if res.status_code != 200:
                    error = get_error_message(res)
                    module.fail_json(
                        msg="Failed to update export {0}. Error: {1}{2}".format(
                            export.name, error, _refusal_hint(module, error)
                        )
                    )

    module.exit_json(changed=(changed_policy or changed_export))


def delete_export(module, blade, export):
    """Delete Filesystem Export

    The export is removed under the name the array returned for it, on the
    array it was read from: the fleet member that context names.
    """
    changed = True
    if not module.check_mode:
        res = blade.delete_file_system_exports(
            names=[export], **_context_kwargs(module)
        )
        if res.status_code != 200:
            module.fail_json(
                msg="Failed to delete export {0}. Error: {1}".format(
                    export, get_error_message(res)
                )
            )
    module.exit_json(changed=changed)


def main():
    argument_spec = purefb_argument_spec()
    argument_spec.update(
        dict(
            name=dict(type="str", required=True),
            server=dict(type="str", default=ARRAY_SERVER),
            filesystem=dict(type="str", required=True),
            rename=dict(type="str"),
            type=dict(type="str", choices=["NFS", "SMB"], default="NFS"),
            state=dict(default="present", choices=["present", "absent"]),
            export_policy=dict(type="str"),
            share_policy=dict(type="str"),
            client_policy=dict(type="str"),
            context=dict(type="str", default=""),
        )
    )

    module = AnsibleModule(argument_spec, supports_check_mode=True)

    state = module.params["state"]
    # No export, file system or server has a name that is empty or holds a
    # comma, * or a control character: for state=absent such an export is
    # absent, which is settled before the array is contacted. The array
    # ignores blanks around a name; the module compares the names, so they
    # are removed.
    absent_unless_one_object_name(module, ["name", "filesystem", "server"])
    if state == "absent":
        for option in ("name", "filesystem", "server"):
            module.params[option] = one_object_name(module.params[option])
    else:
        _check_names(module)
        _check_rename(module)
        _check_policies(module)
    blade = get_system(module)
    api_version = get_rest_api_version(blade)
    # An array below the REST version of the context is in no fleet and its
    # requests take no context, so a context that names another array fails
    # the task here, for every state and in check mode, before anything is
    # read.
    fail_if_context_without_fleet(module, blade, api_version, MIN_API_VERSION)
    if LooseVersion(MIN_API_VERSION) > LooseVersion(api_version):
        # What is left is a context that names this array itself: the task
        # is carried out on it, with requests that take no context.
        module.params["context"] = ""
        if LooseVersion(EXPORT_API_VERSION) > LooseVersion(api_version):
            if state == "absent":
                # An array that is older than exports has none, and no
                # request to ask for one: the export is absent.
                module.exit_json(changed=False)
            module.fail_json(
                msg="FlashBlade REST version not supported. "
                "Minimum version required: {0}".format(EXPORT_API_VERSION)
            )
    if (
        LooseVersion(MIN_API_VERSION) <= LooseVersion(api_version)
        and not module.params["context"]
    ):
        # If no context is provided set the context to the local array name
        fleet_res = blade.get_fleets()
        if fleet_res.status_code == 200 and list(fleet_res.items):
            module.params["context"] = local_array_name(module, blade)
    if state == "present":
        # state=absent does not ask for the server: the array answers the
        # lookup of an export on a server it does not have with no export
        _check_server(module, blade)
    export = get_export(module, blade)

    if state == "present" and not export and not module.params["rename"]:
        _check_create(module, blade)
        _warn_type_transition(module, blade)
        create_export(module, blade)
    elif state == "present" and export:
        modify_export(module, blade, export)
    elif state == "present":
        _settle_missing_rename(module, blade)
    elif state == "absent" and export:
        delete_export(module, blade, export.name)
    elif state == "absent" and not export:
        module.exit_json(changed=False)
    module.exit_json(changed=False)


if __name__ == "__main__":
    main()
