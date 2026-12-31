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


DOCUMENTATION = """
---
module: purefb_groupquota
version_added: "1.7.0"
short_description:  Manage filesystem group quotas
description:
    - This module manages group quotas for filesystems on Everpure FlashBlade.
author: Everpure Ansible Team (@sdodsley) <pure-ansible-team@everpuredata.com>
options:
  name:
    description:
      - Filesystem Name.
      - For a file system in a realm use C(realm::name). The same name
        without the realm is a different file system at the array level.
      - A realm-scoped administrator must use the realm-qualified name; a
        bare name is not placed in, or resolved to, the administrator's realm.
      - A name that holds a comma or a C(*), which the array reads as a list
        of names or as a pattern, is refused with I(state=present).
    required: true
    type: str
  state:
    description:
      - Create, delete or modifies a quota.
      - C(absent) reports no change for a quota that is not there, and for a
        file system that does not exist. No file system and no group has a
        name that is empty or holds a comma, a C(*) or a control character
        such as a line break, so for such a I(name) or I(gname) the task
        reports no change, with a warning, and deletes nothing.
    required: false
    default: present
    type: str
    choices: [ "present", "absent" ]
  quota:
    description:
      - Group quota in M, G, T or P units. This cannot be 0.
      - This value will override the file system's default group quota.
      - Not used with I(state=absent).
    type: str
  gid:
    description:
      - The group id on which the quota is enforced.
      - Cannot be combined with I(gname)
    type: int
  gname:
    description:
      - The group name on which the quota is enforced.
      - Cannot be combined with I(gid)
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

EXAMPLES = """
- name: Create new group (using GID) quota for filesystem named foo
  everpure.flashblade.purefb_groupquota:
    name: foo
    quota: 1T
    gid: 1234
    state: present
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Create new group (using GID) quota for filesystem foo in realm tenant1
  everpure.flashblade.purefb_groupquota:
    name: tenant1::foo
    quota: 1T
    gid: 1234
    state: present
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Create new group (using groupname) quota for filesystem named foo
  everpure.flashblade.purefb_groupquota:
    name: foo
    quota: 1T
    gname: bar
    state: present
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Delete group quota on filesystem foo for group by GID
  everpure.flashblade.purefb_groupquota:
    name: foo
    gid: 1234
    state: absent
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Delete group quota on filesystem foo for group by groupname
  everpure.flashblade.purefb_groupquota:
    name: foo
    gname: bar
    state: absent
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Update group quota on filesystem foo for group by groupname
  everpure.flashblade.purefb_groupquota:
    name: foo
    quota: 20G
    gname: bar
    state: present
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Update group quota on filesystem foo for group by GID
  everpure.flashblade.purefb_groupquota:
    name: foo
    quota: 20G
    gid: 1234
    state: present
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641
"""

RETURN = """
"""

HAS_PYPURECLIENT = True
try:
    from pypureclient.flashblade import GroupQuotaPost, GroupQuotaPatch
except ImportError:
    HAS_PYPURECLIENT = False

CONTEXT_API_VERSION = "2.17"

from ansible.module_utils.basic import AnsibleModule, human_to_bytes
from ansible_collections.everpure.flashblade.plugins.module_utils.purefb import (
    get_system,
    purefb_argument_spec,
)
from ansible_collections.everpure.flashblade.plugins.module_utils.version import (
    LooseVersion,
)
from ansible_collections.everpure.flashblade.plugins.module_utils.common import (
    absent_unless_one_object_name,
    fail_if_context_without_fleet,
    get_error_message,
    get_filesystem,
    get_rest_api_version,
    one_object_name,
    same_object_name,
)


def _named_objects(module):
    """Return what a task names, part by part, for the check of a removal.

    name is realm::name for a file system in a realm, and each part is the
    name of one object. The group of a quota is named by gname.
    """
    realm, separator, name = module.params["name"].rpartition("::")
    parts = {"realm of name": realm} if separator else {}
    parts["name"] = name
    parts["gname"] = module.params["gname"]
    return parts


def _check_name(module):
    """Take name as the name of one file system.

    In a look-up of file systems the array reads a comma in a name as a
    separator of names and * as a pattern, and answers with every file system
    that matches. A quota belongs to one file system, so such a name is
    refused before anything is read, in check mode as well. state absent
    never comes here with such a name: main() has ended that task.
    """
    name = module.params["name"]
    if "," in name or "*" in name:
        module.fail_json(
            msg="name {0} is not the name of one filesystem: the array reads "
            "a comma as a separator of names and * as a pattern.".format(name)
        )


def _check_quota(module):
    """Refuse a quota that is not a size, and a quota of 0.

    The array takes no quota of 0 and a negative number is not a size, so
    the task is refused before anything is read, in check mode as well.
    state absent reads no quota.
    """
    quota = module.params["quota"]
    if module.params["state"] != "present" or quota is None:
        return
    try:
        size = int(human_to_bytes(quota))
    except ValueError:
        module.fail_json(
            msg="quota {0} is not allowed: it is not a size. A quota is a "
            "number of bytes greater than zero, or such a number with a "
            "unit: K, M, G, T or P.".format(quota)
        )
        return
    if size == 0:
        module.fail_json(
            msg="quota {0} is not allowed: a quota must be greater than "
            "zero.".format(quota)
        )


def _local_array_name(module, blade):
    """Return the name of the array, the context of a task that gives none."""
    res = blade.get_arrays()
    if res.status_code != 200:
        module.fail_json(
            msg="Failed to get the name of the array. Error: {0}".format(
                get_error_message(res)
            )
        )
    arrays = list(res.items)
    if not arrays:
        module.fail_json(
            msg="Failed to get the name of the array. Error: the array "
            "returned no array."
        )
    return arrays[0].name


def _quota_of_group(quotas, gname):
    """Return the quota of the group called gname, None when it has none.

    A quota whose group is spelled as given is preferred. Otherwise the name
    is compared without regard to letter case, the way a filter of the array
    compares strings. A quota set by group id may have no group name.
    """
    wanted = gname.lower()
    other_case = None
    for quota in quotas:
        name = getattr(getattr(quota, "group", None), "name", None)
        if not isinstance(name, str):
            continue
        if name == gname:
            return quota
        if other_case is None and name.lower() == wanted:
            other_case = quota
    return other_case


def get_quota(module, blade):
    """Return Filesystem Group Quota or None, fail on a read the array refuses

    A group id is selected with a filter. A group name is looked for in the
    group quotas of the file system instead: the filter syntax of the array
    cannot express a name that holds a single quote.
    """
    api_version = get_rest_api_version(blade)
    kwargs = {"file_system_names": [module.params["name"]]}
    # gid 0 (root) is a valid value, so test for presence rather than truth.
    by_gid = module.params["gid"] is not None
    if by_gid:
        kwargs["filter"] = "group.id=" + str(module.params["gid"])
    if (
        LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
        and module.params["context"]
    ):
        kwargs["context_names"] = [module.params["context"]]
    res = blade.get_quotas_groups(**kwargs)
    if res.status_code != 200:
        # Only an answered read can say that the group has no quota.
        if by_gid:
            group = "GID {0}".format(module.params["gid"])
        else:
            group = "groupname {0}".format(module.params["gname"])
        module.fail_json(
            msg="Failed to read quota for {0} on filesystem {1}. Error: {2}".format(
                group, module.params["name"], get_error_message(res)
            )
        )
    if by_gid:
        quotas = list(res.items)
        return quotas[0] if quotas else None
    return _quota_of_group(res.items, module.params["gname"])


def create_quota(module, blade):
    """Create Filesystem User Quota"""
    changed = True
    api_version = get_rest_api_version(blade)
    if not module.check_mode:
        if module.params["gid"] is not None:
            if (
                LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
                and module.params["context"]
            ):
                res = blade.post_quotas_groups(
                    file_system_names=[module.params["name"]],
                    gids=[module.params["gid"]],
                    quota=GroupQuotaPost(
                        quota=int(human_to_bytes(module.params["quota"]))
                    ),
                    context_names=[module.params["context"]],
                )
            else:
                res = blade.post_quotas_groups(
                    file_system_names=[module.params["name"]],
                    gids=[module.params["gid"]],
                    quota=GroupQuotaPost(
                        quota=int(human_to_bytes(module.params["quota"]))
                    ),
                )
            if res.status_code != 200:
                module.fail_json(
                    msg="Failed to create quota for GID {0} on filesystem {1}. Error: {2}".format(
                        module.params["gid"],
                        module.params["name"],
                        get_error_message(res),
                    )
                )
        else:
            if (
                LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
                and module.params["context"]
            ):
                res = blade.post_quotas_groups(
                    file_system_names=[module.params["name"]],
                    group_names=[module.params["gname"]],
                    quota=GroupQuotaPost(
                        quota=int(human_to_bytes(module.params["quota"]))
                    ),
                    context_names=[module.params["context"]],
                )
            else:
                res = blade.post_quotas_groups(
                    file_system_names=[module.params["name"]],
                    group_names=[module.params["gname"]],
                    quota=GroupQuotaPost(
                        quota=int(human_to_bytes(module.params["quota"]))
                    ),
                )
            if res.status_code != 200:
                module.fail_json(
                    msg="Failed to create quota for groupname {0} on filesystem {1}. Error: {2}".format(
                        module.params["gname"],
                        module.params["name"],
                        get_error_message(res),
                    )
                )
    module.exit_json(changed=changed)


def update_quota(module, blade, current_quota):
    """Upodate Filesystem User Quota"""
    changed = False
    api_version = get_rest_api_version(blade)
    if current_quota.quota != human_to_bytes(module.params["quota"]):
        changed = True
        if not module.check_mode:
            if module.params["gid"] is not None:
                if (
                    LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
                    and module.params["context"]
                ):
                    res = blade.patch_quotas_groups(
                        file_system_names=[module.params["name"]],
                        gids=[module.params["gid"]],
                        quota=GroupQuotaPatch(
                            quota=int(human_to_bytes(module.params["quota"]))
                        ),
                        context_names=[module.params["context"]],
                    )
                else:
                    res = blade.patch_quotas_groups(
                        file_system_names=[module.params["name"]],
                        gids=[module.params["gid"]],
                        quota=GroupQuotaPatch(
                            quota=int(human_to_bytes(module.params["quota"]))
                        ),
                    )
                if res.status_code != 200:
                    module.fail_json(
                        msg="Failed to update quota for GID {0} on filesystem {1}. Error: {2}".format(
                            module.params["gid"],
                            module.params["name"],
                            get_error_message(res),
                        )
                    )
            else:
                if (
                    LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
                    and module.params["context"]
                ):
                    res = blade.patch_quotas_groups(
                        file_system_names=[module.params["name"]],
                        group_names=[module.params["gname"]],
                        quota=GroupQuotaPatch(
                            quota=int(human_to_bytes(module.params["quota"]))
                        ),
                        context_names=[module.params["context"]],
                    )
                else:
                    res = blade.patch_quotas_groups(
                        file_system_names=[module.params["name"]],
                        group_names=[module.params["gname"]],
                        quota=GroupQuotaPatch(
                            quota=int(human_to_bytes(module.params["quota"]))
                        ),
                    )
                if res.status_code != 200:
                    module.fail_json(
                        msg="Failed to update quota for groupname {0} on filesystem {1}. Error: {2}".format(
                            module.params["gname"],
                            module.params["name"],
                            get_error_message(res),
                        )
                    )
    module.exit_json(changed=changed)


def delete_quota(module, blade):
    """Delete Filesystem User Quota"""
    changed = True
    api_version = get_rest_api_version(blade)
    if not module.check_mode:
        if module.params["gid"] is not None:
            if (
                LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
                and module.params["context"]
            ):
                res = blade.delete_quotas_groups(
                    file_system_names=[module.params["name"]],
                    gids=[module.params["gid"]],
                    context_names=[module.params["context"]],
                )
            else:
                res = blade.delete_quotas_groups(
                    file_system_names=[module.params["name"]],
                    gids=[module.params["gid"]],
                )
            if res.status_code != 200:
                module.fail_json(
                    msg="Failed to delete quota for GID {0} on filesystem {1}. Error: {2}".format(
                        module.params["gid"],
                        module.params["name"],
                        get_error_message(res),
                    )
                )
        else:
            if (
                LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
                and module.params["context"]
            ):
                res = blade.delete_quotas_groups(
                    file_system_names=[module.params["name"]],
                    group_names=[module.params["gname"]],
                    context_names=[module.params["context"]],
                )
            else:
                res = blade.delete_quotas_groups(
                    file_system_names=[module.params["name"]],
                    group_names=[module.params["gname"]],
                )
            if res.status_code != 200:
                module.fail_json(
                    msg="Failed to delete quota for groupname {0} on filesystem {1}. Error: {2}".format(
                        module.params["gname"],
                        module.params["name"],
                        get_error_message(res),
                    )
                )
    module.exit_json(changed=changed)


def main():
    argument_spec = purefb_argument_spec()
    argument_spec.update(
        dict(
            name=dict(type="str", required=True),
            gid=dict(type="int"),
            gname=dict(type="str"),
            state=dict(default="present", choices=["present", "absent"]),
            quota=dict(type="str"),
            context=dict(type="str", default=""),
        )
    )

    mutually_exclusive = [["gid", "gname"]]
    required_one_of = [["gid", "gname"]]
    required_if = [["state", "present", ["quota"]]]
    module = AnsibleModule(
        argument_spec,
        mutually_exclusive=mutually_exclusive,
        required_one_of=required_one_of,
        required_if=required_if,
        supports_check_mode=True,
    )

    if not HAS_PYPURECLIENT:
        module.fail_json(msg="py-pure-client sdk is required for this module")

    # No file system and no group has a name that is empty or holds a comma,
    # * or a control character: for state=absent its quota is absent, which
    # is settled before the array is contacted. Any other state is left alone.
    absent_unless_one_object_name(module, _named_objects(module))
    _check_name(module)
    _check_quota(module)
    state = module.params["state"]
    if state == "absent" and module.params["gname"] is not None:
        # The array ignores white space around a name. The group is found
        # by comparing names here, so the name goes without it.
        module.params["gname"] = one_object_name(module.params["gname"])
    blade = get_system(module)
    api_version = get_rest_api_version(blade)
    # Below the REST version of the context no request carries it, so a
    # context that names another array fails the task here, for every state
    # and in check mode, before the file system or a quota is read.
    fail_if_context_without_fleet(module, blade, api_version, CONTEXT_API_VERSION)
    if (
        LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
        and not module.params["context"]
    ):
        # If no context is provided set the context to the local array name
        fleet_res = blade.get_fleets()
        if fleet_res.status_code == 200 and list(fleet_res.items):
            module.params["context"] = _local_array_name(module, blade)
    fsys = get_filesystem(module, blade)
    if not fsys:
        if state == "absent":
            # A file system that does not exist has no quota
            module.exit_json(changed=False)
        module.fail_json(
            msg="Filesystem {0} does not exist.".format(module.params["name"])
        )
    if state == "absent" and same_object_name(
        getattr(fsys, "name", None), module.params["name"]
    ):
        # The quota is read and deleted under the name the array has for the
        # file system, which the task may give in another letter case
        module.params["name"] = fsys.name
    quota = get_quota(module, blade)

    if state == "present" and not quota:
        create_quota(module, blade)
    elif state == "present" and quota:
        update_quota(module, blade, quota)
    elif state == "absent" and quota:
        delete_quota(module, blade)

    module.exit_json(changed=False)


if __name__ == "__main__":
    main()
