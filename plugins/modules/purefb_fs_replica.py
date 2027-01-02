#!/usr/bin/python
# -*- coding: utf-8 -*-

# (c) 2020, Simon Dodsley (simon@everpuredata.com)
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
module: purefb_fs_replica
version_added: '1.0.0'
short_description:  Manage filesystem replica links between Everpure FlashBlades
description:
    - This module manages filesystem replica links between Everpure FlashBlades.
    - A replica link is created to a connected array, see I(target_array). A
      remote realm cannot be given as the target, so the replication of a
      file system in a realm to a remote realm cannot be set up with this
      module.
    - A file system or a snapshot policy in a realm is given by its full name
      C(realm::name). A realm-scoped administrator must use the
      realm-qualified name; a bare name is not resolved to the
      administrator's realm.
    - A realm-scoped administrator whose realm has a realm connection is
      shown the array connection with its remote name, status, type and
      version and without its addresses, so for such an administrator
      I(target_array) finds the array by its name only.
author: Everpure Ansible Team (@sdodsley) <pure-ansible-team@everpuredata.com>
options:
  name:
    description:
      - Local Filesystem Name.
      - A file system in a realm is named C(realm::name). The same name
        without the realm is a different file system at the array level.
      - This is the name of one file system. A I(name), I(target_array),
        I(target_fs) or I(policy) that holds a C(*) or a comma, which the
        array reads as a pattern or as a list of names, is refused with
        I(state=present).
      - With I(state=absent) a I(name), I(target_array) or I(policy) that
        cannot be the name of one object names nothing that is there. The
        task reports no change, with a warning, and removes nothing.
    required: true
    type: str
  state:
    description:
      - Creates or modifies a filesystem replica link.
      - With I(state=absent) and I(policy) set, the policy is removed from
        the replica link. Without I(policy) the replica link itself is
        deleted (requires REST 2.10 or higher).
      - I(state=absent) reports no change when the file system, the replica
        link or the policy does not exist, or when the policy is not
        attached to the replica link. I(target_fs), I(link_type) and
        I(remote_default_exports) are not used.
    required: false
    default: present
    type: str
    choices: [ "present", "absent" ]
  target_array:
    description:
      - Remote array name to create replica on.
      - To create a replica link this must be the name or the management
        address of a connected array (see
        M(everpure.flashblade.purefb_connect)). The name of a remote realm
        is not accepted.
      - The name of the array is not case sensitive.
      - When the local filesystem replicates to several arrays (fan-out),
        this selects the replica link the module acts on.
      - Required with I(state=absent) for a file system that has replica
        links to more than one array. Without it the task removes the only
        replica link of the file system, or the policy from that link, and
        fails, removing nothing, when the file system has several replica
        links. A policy that is on none of them is no change.
      - Required with I(state=present) to add I(policy) to a replica link,
        or to use I(replicate_now), for a file system that has replica links
        to more than one array. Without it the task fails, changing nothing.
        A I(policy) that is on every one of them already is no change.
      - Required with I(state=present) and I(link_type) for such a file
        system as well, because I(link_type) is compared with the replica
        link the task names. Without it the task fails, unless every one of
        the replica links has that type.
      - An existing replica link is found by the name or the management
        address of its array whatever the status of the array connection.
    required: false
    type: str
  target_fs:
    description:
      - Name of target filesystem name
      - If not supplied, will default to I(name) as given, including the
        realm of a C(realm::name) name.
    type: str
    required: false
  policy:
    description:
      - Name of filesystem snapshot policy to apply to the replica link.
      - A snapshot policy in a realm is named C(realm::name).
      - Policies cannot be attached to C(partial-replica) links.
      - With I(state=absent) an empty string is not the name of a policy and
        does not stand for the replica link. The task reports no change, with
        a warning. To delete the replica link leave I(policy) out.
    required: false
    type: str
  in_progress:
    description:
     - Confirmation that you wish to delete a filesystem replica link
     - This may cancel any in-progress replication transfers)
     - The array can refuse to delete a replica link that has replicated
       unless this is set, also when no transfer is shown as in progress.
    type: bool
    default: false
  link_type:
    description:
      - Type of replica link to create.
      - C(full-replica) replicates whole snapshots to the target.
        C(partial-replica) is a rapid file replication link that replicates
        metadata and transfers file data on demand.
      - When omitted the array creates a C(full-replica) link.
      - The type of an existing link cannot be changed; specifying a
        different type for an existing link fails. For a file system that
        has replica links to more than one array the link is the one
        I(target_array) names.
      - A C(partial-replica) link cannot carry policies and cannot be deleted
        with I(state=absent); the array removes it when the replica
        filesystem on the target array is destroyed and eradicated.
      - Requires REST 2.17 or higher.
    type: str
    choices: [ "full-replica", "partial-replica" ]
    version_added: '1.30.0'
  replicate_now:
    description:
      - Trigger an immediate synchronisation of an existing C(partial-replica)
        link to I(target_array).
      - This is an action, not a state; the module always reports a change
        and performs nothing in check mode.
      - Requires REST 2.17 or higher.
    type: bool
    default: false
    version_added: '1.30.0'
  remote_default_exports:
    description:
      - Protocols for which the array creates default exports on the array
        level default server for the remote filesystem when the link is
        created. The NFS export uses the rules C(*(rw,no_root_squash)) and
        the SMB export the default policies.
      - An empty list creates no default exports. When omitted the array
        creates both NFS and SMB exports.
      - Only used when the link is created; the array does not report the
        value afterwards, so it is not compared on an existing link.
      - Requires REST 2.25 or higher.
    type: list
    elements: str
    choices: [ "nfs", "smb" ]
    version_added: '1.30.0'
notes:
    - In check mode the module checks that the local file system and the
      policy exist and that I(target_array) is a connected array. Whether the
      array accepts the replica link, for example for a file system in a
      realm, is only known when the request is sent.
    - The array does not show the replica links of a destroyed file system.
      I(state=present) is refused for a destroyed file system; recover it
      first, see M(everpure.flashblade.purefb_fs). I(state=absent) finds no
      replica link and reports no change. For some seconds after the file
      system is recovered the array may still not show its replica link.
extends_documentation_fragment:
    - everpure.flashblade.everpure.fb
"""

EXAMPLES = """
- name: Create new filesystem replica from foo to bar on arrayB
  everpure.flashblade.purefb_fs_replica:
    name: foo
    target_array: arrayB
    target_fs: bar
    policy: daily
    state: present
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Create a replica link without default exports on the remote filesystem
  everpure.flashblade.purefb_fs_replica:
    name: foo
    target_array: arrayB
    remote_default_exports: []
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Create a partial-replica (rapid file replication) link with an NFS export only
  everpure.flashblade.purefb_fs_replica:
    name: foo
    target_array: arrayB
    link_type: partial-replica
    remote_default_exports:
      - nfs
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Synchronise the partial-replica link from foo to arrayB now
  everpure.flashblade.purefb_fs_replica:
    name: foo
    target_array: arrayB
    replicate_now: true
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Add new snapshot policy to existing filesystem replica link
  everpure.flashblade.purefb_fs_replica:
    name: foo
    policy: weekly
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Delete snapshot policy from filesystem replica foo
  everpure.flashblade.purefb_fs_replica:
    name: foo
    policy: weekly
    state: absent
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Delete the filesystem replica link for foo
  everpure.flashblade.purefb_fs_replica:
    name: foo
    state: absent
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641
"""

RETURN = """
"""

HAS_PYPURECLIENT = True
try:
    from pypureclient.flashblade import FileSystemReplicaLink, LocationReference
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
    get_error_message,
    get_rest_api_version,
)

DELETE_RL_API_VERSION = "2.10"
LINK_TYPE_API_VERSION = "2.17"
REMOTE_EXPORTS_API_VERSION = "2.25"
PARTIAL_REPLICA = "partial-replica"
CONNECTED = ("connected", "connecting", "partially_connected")


def _realm_of(name):
    """Return the realm of a realm::name name, empty for an array-level name."""
    return name.rpartition("::")[0]


def _same_name(first, second):
    """Return True when the array reads both names as the same name.

    The array matches names without regard to case. A name the array did
    not return is the same as no name.
    """
    return (first or "").lower() == (second or "").lower()


def _check_names(module):
    """Take name, target_array, target_fs and policy as one name each.

    In a look-up the array reads * in a name as a pattern and a comma as a
    separator of names, and answers with every object that matches, so a
    task with such a name would go on with the first of several file
    systems, replica links or policies. It is refused before anything is
    read. The array ignores blanks around a name; they are removed here
    because target_array is compared in the module.

    A task that removes does not use target_fs, so it is not looked at for
    state=absent. The other names of such a task are settled before this is
    called: a value that cannot be the name of one object ends the task
    unchanged.
    """
    options = ("name", "target_array", "target_fs", "policy")
    for option in options:
        if module.params[option]:
            module.params[option] = module.params[option].strip()
    if not module.params["name"]:
        module.fail_json(msg="name is empty; it takes the name of one file system.")
    for option in options:
        if option == "target_fs" and module.params["state"] == "absent":
            continue
        value = module.params[option]
        if value and ("*" in value or "," in value):
            module.fail_json(
                msg="{0} {1} is not one name: the array reads * as a pattern "
                "and a comma as a separator of names.".format(option, value)
            )


def _settle_empty_policy(module):
    """End a removing task whose policy is an empty string.

    A policy that is left out stands for the replica link itself. An empty
    string, or blanks only, is not the name of a policy, and is never read
    as no policy, which would delete the replica link. No replica link
    carries a policy without a name, so the answer is known before the array
    is asked: the task ends with no change and a warning, because the
    replica link is deleted by a task without policy. state=present does not
    come here: there an empty policy is a policy that is not given.
    """
    policy = module.params["policy"]
    if module.params["state"] != "absent" or policy is None or policy.strip():
        return
    msg = (
        "policy is an empty string, which is not the name of a policy, so "
        "nothing is removed. To delete the replica link of file system {0} "
        "leave policy out.".format(module.params["name"].strip())
    )
    module.warn(msg)
    module.exit_json(changed=False, msg=msg)


def _items(module, res, what, absent_ok=False):
    """Return the items a read answered with.

    A read that does not answer 200 fails the task with the array's message,
    so a refused read is never a traceback and never taken for a missing
    object. With absent_ok the array's "does not exist" is an empty list:
    only that answer means absent.
    """
    if res.status_code == 200:
        return list(res.items)
    error = get_error_message(res)
    if not (absent_ok and "does not exist" in str(error).lower()):
        module.fail_json(msg="Failed to read {0}. Error: {1}".format(what, error))
    return []


def get_local_fs(module, blade):
    """Return Filesystem or None"""
    items = _items(
        module,
        blade.get_file_systems(names=[module.params["name"]]),
        "file system {0}".format(module.params["name"]),
        absent_ok=True,
    )
    return items[0] if items else None


def _local_links(module, blade):
    """Return the Filesystem Replica Links of the file system."""
    return _items(
        module,
        blade.get_file_system_replica_links(
            local_file_system_names=[module.params["name"]]
        ),
        "the replica links of file system {0}".format(module.params["name"]),
        absent_ok=True,
    )


def get_local_rl(module, blade):
    """Return the Filesystem Replica Link to act on, or None.

    A filesystem can replicate to several arrays (fan-out). When target_array
    is given, only the link to that array counts. Without it the only link
    of the file system is the one. Where the file system has several links,
    nothing in the task picks the link that a policy is added to, that
    replicates now or that link_type is compared with: the task fails, in
    check mode as well, and nothing is changed, as a removing task does. A
    task that says the same of every link goes on with the first one: a
    task that adds no policy, does not replicate and gives no link_type,
    and a task whose policy is on every link already and whose link_type
    is the type of every link.
    """
    links = _local_links(module, blade)
    if not links:
        return None
    if not module.params["target_array"]:
        if len(links) > 1 and (
            _link_type_of_some_links_only(module, links)
            or _changes_a_link(module, blade, links)
        ):
            module.fail_json(msg=_several_links_message(module, links))
        return links[0]
    return _link_to_target(module, blade, links)


def _link_type_of_some_links_only(module, links):
    """Return True when link_type is not the type of every one of several
    replica links.

    link_type is compared with the type of the link the task means. Where
    one of the links has another type, the answer depends on the link, and
    the first link the array lists is not the link of the task. A type
    that every link has is the type of the link whichever is meant, as a
    policy that is on every link is no change. A link whose type the array
    does not return is not compared, as for the only link of a file system.
    """
    link_type = module.params["link_type"]
    if not link_type:
        return False
    types = [getattr(link, "link_type", None) for link in links]
    return any(existing and existing != link_type for existing in types)


def _changes_a_link(module, blade, links):
    """Return True when the task would change one of several replica links.

    To replicate now changes a link. To add a policy changes one unless the
    policy is on every link already: that is no change whichever link is
    meant, as a policy that is on none of them is no change for a removal.
    """
    if module.params["replicate_now"]:
        return True
    if not module.params["policy"]:
        return False
    return not all(_rl_has_policy(module, blade, link) for link in links)


def _link_to_target(module, blade, links):
    """Return the link to target_array among the links, or None."""
    target = module.params["target_array"]
    for link in links:
        if _same_name(link.remote.name, target):
            return link
    # target_array may be the management address rather than the array name.
    # A replica link stays on the array while its array connection is down,
    # so the address is looked up in every connection, whatever its status.
    remote_name = _remote_of_address(module, _array_connections(module, blade))
    if remote_name:
        for link in links:
            if _same_name(link.remote.name, remote_name):
                return link
    return None


def _links_to_remove(module, blade):
    """Return the replica links that a removing task can mean.

    With target_array that is the link to that array, or no link. Without
    it every link of the file system is one: the task names none of them,
    so the first link is never taken for the others.
    """
    links = _local_links(module, blade)
    if links and module.params["target_array"]:
        link = _link_to_target(module, blade, links)
        return [link] if link else []
    return links


def _several_links_message(module, links):
    """Say that the task does not name one of several replica links."""
    return (
        "File system {0} has replica links to more than one array ({1}). "
        "Name the array of the replica link to manage with the target_array "
        "parameter.".format(
            module.params["name"],
            ", ".join(link.remote.name for link in links),
        )
    )


def _rl_has_policy(module, blade, link):
    """Return True if the policy is attached to the replica link."""
    res = blade.get_file_system_replica_links_policies(
        local_file_system_names=[module.params["name"]],
        policy_names=[module.params["policy"]],
        remote_names=[link.remote.name],
    )
    return bool(
        _items(
            module,
            res,
            "the policies of the replica link from {0} to {1}".format(
                module.params["name"], link.remote.name
            ),
            absent_ok=True,
        )
    )


def _get_policy(module, blade):
    """Return the snapshot policy that policy names, or None."""
    policy = module.params["policy"]
    items = _items(
        module,
        blade.get_policies(names=[policy]),
        "policy {0}".format(policy),
        absent_ok=True,
    )
    return items[0] if items else None


def _check_policy(module, blade):
    """Fail unless policy is the name of a snapshot policy the array has."""
    if not _get_policy(module, blade):
        module.fail_json(
            msg="Selected policy {0} does not exist.".format(module.params["policy"])
        )


def _array_connections(module, blade):
    """Return the array connections this identity can see."""
    return _items(module, blade.get_array_connections(), "the array connections")


def _connected_target(module, connections):
    """Return the usable array connection target_array names, or None.

    The connection carries the name the array has for the remote array, so
    a target given in another letter case, or by its management address, is
    addressed by that name.
    """
    wanted = module.params["target_array"]
    for target in connections:
        if (
            _same_name(target.remote.name, wanted)
            or _same_name(target.management_address, wanted)
        ) and target.status in CONNECTED:
            return target
    return None


def _remote_of_address(module, connections):
    """Return the name of the array whose management address is target_array.

    The status of the array connection is not looked at: this finds the
    array of an existing replica link, which does not need a connected array.
    """
    wanted = module.params["target_array"]
    for connection in connections:
        if _same_name(connection.management_address, wanted):
            return connection.remote.name
    return None


def _check_destroyed(module, file_system):
    """Refuse to declare a replica link for a destroyed file system.

    The array answers the link read of a destroyed file system with no link,
    whether it has one or not. A link cannot be declared on that answer: the
    array would be asked to create a link that may be there. It is refused
    here, before the check-mode exit. state=absent does not come here: with
    no link shown it sends nothing and reports no change.
    """
    if getattr(file_system, "destroyed", False):
        module.fail_json(
            msg="File system {0} is destroyed and the array does not show the "
            "replica links of a destroyed file system. Recover the file system "
            "to manage its replica link.".format(module.params["name"])
        )


def _not_connected_message(module, connections):
    """Say why target_array is not a connected array.

    The array may show no array connection to the identity of the task; a
    realm-scoped administrator whose realm has a realm connection is shown
    the array connection. The module resolves target_array against the
    array connections only, so a remote realm is never found.
    """
    msg = "Target array {0} is not connected".format(module.params["target_array"])
    if not connections:
        msg += ": no array connection is visible to this identity"
    if _realm_of(module.params["name"]):
        msg += (
            ". File system {0} is in a realm; target_array takes a connected "
            "array, a remote realm is not supported as the target".format(
                module.params["name"]
            )
        )
    return msg


def _remote_default_exports(exports):
    """Encode the remote_default_exports query parameter.

    The array wants the literal quoted empty string to create no default
    exports: an empty list (or a bare empty string) is serialised as an
    empty parameter and rejected with "Missing or invalid parameter".
    """
    if not exports:
        return ['""']
    return [protocol for protocol in ("nfs", "smb") if protocol in exports]


def create_rl(module, blade):
    """Create Filesystem Replica Link"""
    changed = True
    if not module.params["target_array"]:
        module.fail_json(msg="target_array is required to create a replica link.")
    # Validate the target connection before the check-mode exit so that a
    # check-mode run fails the same way the real run would.
    connections = _array_connections(module, blade)
    remote_array = _connected_target(module, connections)
    if not remote_array:
        module.fail_json(msg=_not_connected_message(module, connections))
    if not module.check_mode:
        if not module.params["target_fs"]:
            module.params["target_fs"] = module.params["name"]
        link_body = {}
        if module.params["link_type"]:
            link_body["link_type"] = module.params["link_type"]
        if module.params["policy"]:
            link_body["policies"] = [LocationReference(name=module.params["policy"])]
        post_kwargs = {
            "local_file_system_names": [module.params["name"]],
            "remote_file_system_names": [module.params["target_fs"]],
            "remote_names": [remote_array.remote.name],
            "file_system_replica_link": FileSystemReplicaLink(**link_body),
        }
        if module.params["remote_default_exports"] is not None:
            post_kwargs["remote_default_exports"] = _remote_default_exports(
                module.params["remote_default_exports"]
            )
        res = blade.post_file_system_replica_links(**post_kwargs)
        if res.status_code != 200:
            module.fail_json(
                msg="Failed to create filesystem replica link for {0}. Error: {1}".format(
                    module.params["name"], get_error_message(res)
                )
            )
    module.exit_json(changed=changed)


def replicate_rl(module, blade, link):
    """Trigger an immediate synchronisation of a partial-replica link"""
    changed = True
    if not module.check_mode:
        res = blade.patch_file_system_replica_links(
            local_file_system_names=[module.params["name"]],
            remote_names=[link.remote.name],
            replicate_now=True,
        )
        if res.status_code != 200:
            module.fail_json(
                msg="Failed to replicate {0} to {1} now. Error: {2}".format(
                    module.params["name"],
                    link.remote.name,
                    get_error_message(res),
                )
            )
    module.exit_json(changed=changed)


def add_rl_policy(module, blade, link):
    """Add Policy to Filesystem Replica Link"""
    changed = False
    remote_name = link.remote.name
    if not _rl_has_policy(module, blade, link):
        changed = True
        if not module.check_mode:
            res = blade.post_file_system_replica_links_policies(
                policy_names=[module.params["policy"]],
                local_file_system_names=[module.params["name"]],
                remote_names=[remote_name],
            )
            if res.status_code != 200:
                module.fail_json(
                    msg="Failed to add policy {0} to replica link {1}. Error: {2}".format(
                        module.params["policy"],
                        module.params["name"],
                        get_error_message(res),
                    )
                )
    module.exit_json(changed=changed)


def delete_rl_policy(module, blade, local_fs, links):
    """Delete Policy from Filesystem Replica Link

    links are the replica links the task can mean: the link to target_array,
    or every link of the file system when target_array is not given.

    Nothing is removed, and nothing changes, where the policy cannot be on
    a link: there is no link, the link is a partial-replica link, which
    carries no policy, the policy does not exist, or it is not attached.
    Where the file system has several links and target_array names none,
    nothing in the task picks the link to take the policy from: the task
    fails, in check mode as well, and the policy is left where it is. The
    policy is removed under the names the array has for the file system and
    the policy.
    """
    holders = [
        link for link in links if getattr(link, "link_type", None) != PARTIAL_REPLICA
    ]
    policy = _get_policy(module, blade) if holders else None
    if policy:
        holders = [link for link in holders if _rl_has_policy(module, blade, link)]
    if not policy or not holders:
        module.exit_json(changed=False)
    if len(links) > 1:
        module.fail_json(msg=_several_links_message(module, links))
    if not module.check_mode:
        res = blade.delete_file_system_replica_links_policies(
            policy_names=[policy.name],
            local_file_system_names=[local_fs.name],
            remote_names=[holders[0].remote.name],
        )
        if res.status_code != 200:
            module.fail_json(
                msg="Failed to remove policy {0} from replica link {1}. Error: {2}".format(
                    module.params["policy"],
                    module.params["name"],
                    get_error_message(res),
                )
            )
    module.exit_json(changed=True)


def delete_rl(module, blade, local_fs, link):
    """Delete filesystem replica link

    The link is removed under the name the array has for the file system.
    """
    changed = True
    remote_name = link.remote.name
    remote_fs = link.remote_file_system.name
    if not module.check_mode:
        res = blade.delete_file_system_replica_links(
            local_file_system_names=[local_fs.name],
            remote_file_system_names=[remote_fs],
            remote_names=[remote_name],
            cancel_in_progress_transfers=module.params["in_progress"],
        )
        if res.status_code != 200:
            module.fail_json(
                msg="Failed to delete replica link from {0} to {1}:{2}. Error: {3}".format(
                    module.params["name"],
                    remote_name,
                    remote_fs,
                    get_error_message(res),
                )
            )
    module.exit_json(changed=changed)


def main():
    argument_spec = purefb_argument_spec()
    argument_spec.update(
        dict(
            name=dict(type="str", required=True),
            target_fs=dict(type="str"),
            target_array=dict(type="str"),
            policy=dict(type="str"),
            in_progress=dict(type="bool", default=False),
            state=dict(default="present", choices=["present", "absent"]),
            link_type=dict(type="str", choices=["full-replica", PARTIAL_REPLICA]),
            replicate_now=dict(type="bool", default=False),
            remote_default_exports=dict(
                type="list", elements="str", choices=["nfs", "smb"]
            ),
        )
    )

    module = AnsibleModule(argument_spec, supports_check_mode=True)

    if not HAS_PYPURECLIENT:
        module.fail_json(msg="py-pure-client sdk is required for this module")

    state = module.params["state"]
    replicate_now = module.params["replicate_now"]
    if replicate_now and state == "absent":
        module.fail_json(msg="replicate_now cannot be combined with state=absent")
    # No file system, array or policy has a name that is empty or holds a
    # comma, * or a control character: for state=absent what such a name
    # stands for is absent, which is settled before the array is contacted.
    # An empty target_array is an option that is not given. An empty policy
    # is not: it names no policy and never stands for the replica link.
    absent_unless_one_object_name(module, ["name"])
    _settle_empty_policy(module)
    absent_unless_one_object_name(module, ["target_array", "policy"], skip_empty=True)
    _check_names(module)
    policy = module.params["policy"]
    link_type = module.params["link_type"]
    blade = get_system(module)
    versions = get_rest_api_version(blade)

    if state == "absent":
        # A removal uses neither link_type nor remote_default_exports, so
        # they are not judged, and what is not there is not removed.
        local_fs = get_local_fs(module, blade)
        if not local_fs:
            module.exit_json(changed=False)
        links = _links_to_remove(module, blade)
        if policy:
            delete_rl_policy(module, blade, local_fs, links)
        if not links:
            module.exit_json(changed=False)
        if len(links) > 1:
            module.fail_json(msg=_several_links_message(module, links))
        link = links[0]
        if getattr(link, "link_type", None) == PARTIAL_REPLICA:
            module.fail_json(
                msg="Replica link from {0} to {1} is partial-replica and cannot be deleted; "
                "destroy and eradicate the replica filesystem {2} on {1} instead".format(
                    module.params["name"],
                    link.remote.name,
                    link.remote_file_system.name,
                )
            )
        if LooseVersion(DELETE_RL_API_VERSION) > LooseVersion(versions):
            module.fail_json(msg="Deleting a replica link requires REST 2.10 or higher")
        delete_rl(module, blade, local_fs, link)

    # Version and combination gates come first so that nothing is written on
    # an array that cannot honour the request.
    if link_type and LooseVersion(LINK_TYPE_API_VERSION) > LooseVersion(versions):
        module.fail_json(
            msg="link_type requires REST {0} or higher".format(LINK_TYPE_API_VERSION)
        )
    if replicate_now and LooseVersion(LINK_TYPE_API_VERSION) > LooseVersion(versions):
        module.fail_json(
            msg="replicate_now requires REST {0} or higher".format(
                LINK_TYPE_API_VERSION
            )
        )
    if module.params["remote_default_exports"] is not None and LooseVersion(
        REMOTE_EXPORTS_API_VERSION
    ) > LooseVersion(versions):
        module.fail_json(
            msg="remote_default_exports requires REST {0} or higher".format(
                REMOTE_EXPORTS_API_VERSION
            )
        )
    if link_type == PARTIAL_REPLICA and policy:
        module.fail_json(msg="Policies cannot be attached to partial-replica links")

    local_fs = get_local_fs(module, blade)
    if not local_fs:
        module.fail_json(
            msg="Selected local filesystem {0} does not exist.".format(
                module.params["name"]
            )
        )
    local_replica_link = get_local_rl(module, blade)
    if state == "present" and not local_replica_link:
        _check_destroyed(module, local_fs)

    existing_type = None
    if local_replica_link:
        existing_type = getattr(local_replica_link, "link_type", None)
        if link_type and existing_type and link_type != existing_type:
            module.fail_json(
                msg="Replica link from {0} to {1} is {2}; link_type cannot be changed".format(
                    module.params["name"],
                    local_replica_link.remote.name,
                    existing_type,
                )
            )
    partial_link = existing_type == PARTIAL_REPLICA
    if partial_link and policy:
        module.fail_json(
            msg="Replica link from {0} to {1} is partial-replica; "
            "policies cannot be attached to or removed from partial-replica links".format(
                module.params["name"], local_replica_link.remote.name
            )
        )

    if policy:
        # Replica link policies are snapshot policies; validate against the
        # policies collection, not against links the policy is attached to.
        _check_policy(module, blade)

    if replicate_now:
        if not local_replica_link:
            module.fail_json(
                msg="replicate_now requires an existing replica link for {0}".format(
                    module.params["name"]
                )
            )
        if not partial_link:
            module.fail_json(
                msg="replicate_now is only supported on partial-replica links"
            )
        replicate_rl(module, blade, local_replica_link)

    if state == "present" and not local_replica_link:
        create_rl(module, blade)
    elif state == "present" and local_replica_link and policy:
        add_rl_policy(module, blade, local_replica_link)

    module.exit_json(changed=False)


if __name__ == "__main__":
    main()
