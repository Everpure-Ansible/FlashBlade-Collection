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
module: purefb_userquota
version_added: "1.7.0"
short_description:  Manage filesystem user quotas
description:
    - This module manages user hard quotas for filesystems on Everpure FlashBlade.
author: Everpure Ansible Team (@sdodsley) <pure-ansible-team@everpuredata.com>
options:
  name:
    description:
      - Filesystem Name.
      - For a filesystem in a realm use C(realm::name). The same name without
        the realm is a different filesystem at the array level, with its own
        quotas.
      - A realm-scoped administrator must use the realm-qualified name; a bare
        name is not resolved to a filesystem in the administrator's realm.
      - A name that holds a comma or a C(*), which the array reads as a list
        of names or as a pattern, is refused with I(state=present).
    required: true
    type: str
  state:
    description:
      - Create, delete or modifies a quota.
      - C(absent) reports no change for a quota that is not there, and for a
        file system that does not exist. No file system and no user has a
        name that is empty or holds a comma, a C(*) or a control character
        such as a line break, so for such a I(name) or I(uname) the task
        reports no change, with a warning, and deletes nothing. A task that
        removes reads one name with a comma before or after it, such as
        C(name,), as that name, as the array does.
    required: false
    default: present
    type: str
    choices: [ "present", "absent" ]
  quota:
    description:
      - User quota in M, G, T or P units. This cannot be 0.
      - This value will override the file system's default user quota.
      - Not used with I(state=absent).
    type: str
  uid:
    description:
      - The user id on which the quota is enforced.
      - Cannot be combined with I(uname)
    type: int
  uname:
    description:
      - The user name on which the quota is enforced.
      - Cannot be combined with I(uid)
    type: str
  context:
    description:
    - Name of fleet member on which to perform the operation.
    - This requires the array receiving the request is a member of a fleet
      and the context name to be a member of the same fleet.
    - An array on a Purity//FB version without fleets (REST API below 2.17)
      takes no context. There the option is ignored and the task is carried
      out on the array that receives the request.
    type: str
    default: ""
    version_added: "1.22.0"
extends_documentation_fragment:
    - everpure.flashblade.everpure.fb
"""

EXAMPLES = """
- name: Create new user (using UID) quota for filesystem named foo
  everpure.flashblade.purefb_userquota:
    name: foo
    quota: 1T
    uid: 1234
    state: present
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Create new user (using UID) quota for filesystem foo in realm tenant1
  everpure.flashblade.purefb_userquota:
    name: tenant1::foo
    quota: 1T
    uid: 1234
    state: present
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Create new user (using username) quota for filesystem named foo
  everpure.flashblade.purefb_userquota:
    name: foo
    quota: 1T
    uname: bar
    state: present
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Delete user quota on filesystem foo for user by UID
  everpure.flashblade.purefb_userquota:
    name: foo
    uid: 1234
    state: absent
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Delete user quota on filesystem foo for user by username
  everpure.flashblade.purefb_userquota:
    name: foo
    uname: bar
    state: absent
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Update user quota on filesystem foo for user by username
  everpure.flashblade.purefb_userquota:
    name: foo
    quota: 20G
    uname: bar
    state: present
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Update user quota on filesystem foo for user by UID
  everpure.flashblade.purefb_userquota:
    name: foo
    quota: 20G
    uid: 1234
    state: present
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641
"""

RETURN = """
"""

HAS_PYPURECLIENT = True
try:
    from pypureclient.flashblade import UserQuotaPost, UserQuotaPatch
except ImportError:
    HAS_PYPURECLIENT = False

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
    get_error_message,
    get_filesystem,
    get_rest_api_version,
    local_array_name,
    one_object_name,
    same_object_name,
    use_removed_object_name,
)

CONTEXT_API_VERSION = "2.17"


def _named_objects(module):
    """Return what a task names, part by part, for the check of a removal.

    name is realm::name for a file system in a realm, and each part is the
    name of one object. The user of a quota is named by uname.
    """
    realm, separator, name = module.params["name"].rpartition("::")
    parts = {"realm of name": realm} if separator else {}
    parts["name"] = name
    parts["uname"] = module.params["uname"]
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


def _quota_of_user(quotas, uname):
    """Return the quota of the user called uname, None when it has none.

    A quota whose user is spelled as given is preferred. Otherwise the name
    is compared without regard to letter case, the way a filter of the array
    compares strings. A quota set by user id may have no user name.
    """
    wanted = uname.lower()
    other_case = None
    for quota in quotas:
        name = getattr(getattr(quota, "user", None), "name", None)
        if not isinstance(name, str):
            continue
        if name == uname:
            return quota
        if other_case is None and name.lower() == wanted:
            other_case = quota
    return other_case


def _first_quota_of_user(quotas, uname):
    """Return the quota whose user is called uname, None when none is.

    A quota whose user is spelled as given is preferred: user names come
    from a directory, which can hold two names that differ in letter case
    only, while a filter of the array compares without regard to it.
    Otherwise the first quota is taken whose user has the name without
    regard to letter case and to white space around it. A filter reads a *
    in its value as a pattern and a value in parentheses as a list of names,
    so its answer can hold the quota of a user the task does not name: such
    a quota is never returned.
    """
    other_case = None
    for quota in quotas:
        name = getattr(getattr(quota, "user", None), "name", None)
        if name == uname:
            return quota
        if other_case is None and same_object_name(name, uname):
            other_case = quota
    return other_case


def _user_name_filter(module):
    """Return the filter that selects the quota of the user called uname.

    The array takes the value of a filter in single or in double quotes and
    reads a quote of the enclosing kind inside the value as its end, so it
    refuses a name with a single quote that is written in single quotes.
    That says nothing about the quota, so such a name is written in double
    quotes. None for a name that no filter can express as it is: one that
    holds both kinds of quote, and one in parentheses, which a filter reads
    as a list of names or refuses.
    """
    uname = module.params["uname"]
    if uname.startswith("(") and uname.endswith(")"):
        return None
    if "'" in uname:
        if '"' in uname:
            return None
        return 'user.name="{0}"'.format(uname)
    return "user.name='" + uname + "'"


def get_quota(module, blade):
    """Return Filesystem User Quota or None, fail on a read the array refuses

    A user is selected with a filter, see _user_name_filter(). A name that
    no filter can express is looked for in the user quotas of the file
    system instead. The filter narrows the answer, it does not decide it:
    only a quota whose user is called uname is returned.
    """
    versions = get_rest_api_version(blade)
    uname = module.params["uname"]
    name_filter = None
    if module.params["uid"] is None:
        name_filter = _user_name_filter(module)
    listed = module.params["uid"] is None and name_filter is None
    # uid 0 (root) is a valid value, so test for presence rather than truth.
    if module.params["uid"] is not None:
        if (
            LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
            and module.params["context"]
        ):
            res = blade.get_quotas_users(
                file_system_names=[module.params["name"]],
                filter="user.id=" + str(module.params["uid"]),
                context_names=[module.params["context"]],
            )
        else:
            res = blade.get_quotas_users(
                file_system_names=[module.params["name"]],
                filter="user.id=" + str(module.params["uid"]),
            )
    elif listed:
        kwargs = {"file_system_names": [module.params["name"]]}
        if (
            LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
            and module.params["context"]
        ):
            kwargs["context_names"] = [module.params["context"]]
        res = blade.get_quotas_users(**kwargs)
    else:
        if (
            LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
            and module.params["context"]
        ):
            res = blade.get_quotas_users(
                file_system_names=[module.params["name"]],
                filter=name_filter,
                context_names=[module.params["context"]],
            )
        else:
            res = blade.get_quotas_users(
                file_system_names=[module.params["name"]],
                filter=name_filter,
            )
    if res.status_code != 200:
        # Only an answered read can say that the user has no quota.
        if module.params["uid"] is not None:
            module.fail_json(
                msg="Failed to read quota for UID {0} on filesystem {1}. Error: {2}".format(
                    module.params["uid"],
                    module.params["name"],
                    get_error_message(res),
                )
            )
        else:
            module.fail_json(
                msg="Failed to read quota for username {0} on filesystem {1}. Error: {2}".format(
                    module.params["uname"],
                    module.params["name"],
                    get_error_message(res),
                )
            )
    if listed:
        return _quota_of_user(res.items, uname)
    if module.params["uid"] is None:
        return _first_quota_of_user(res.items, uname)
    if res.total_item_count != 0:
        return list(res.items)[0]
    return None


def create_quota(module, blade):
    """Create Filesystem User Quota"""
    changed = True
    versions = get_rest_api_version(blade)
    quota = int(human_to_bytes(module.params["quota"]))
    if not module.check_mode:
        if module.params["uid"] is not None:
            if (
                LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
                and module.params["context"]
            ):
                res = blade.post_quotas_users(
                    file_system_names=[module.params["name"]],
                    uids=[module.params["uid"]],
                    quota=UserQuotaPost(quota=quota),
                    context_names=[module.params["context"]],
                )
            else:
                res = blade.post_quotas_users(
                    file_system_names=[module.params["name"]],
                    uids=[module.params["uid"]],
                    quota=UserQuotaPost(quota=quota),
                )
        else:
            if (
                LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
                and module.params["context"]
            ):
                res = blade.post_quotas_users(
                    file_system_names=[module.params["name"]],
                    user_names=[module.params["uname"]],
                    quota=UserQuotaPost(quota=quota),
                    context_names=[module.params["context"]],
                )
            else:
                res = blade.post_quotas_users(
                    file_system_names=[module.params["name"]],
                    user_names=[module.params["uname"]],
                    quota=UserQuotaPost(quota=quota),
                )
        if res.status_code != 200:
            if module.params["uid"] is not None:
                module.fail_json(
                    msg="Failed to create quota for UID {0} on filesystem {1}. Error: {2}".format(
                        module.params["uid"],
                        module.params["name"],
                        get_error_message(res),
                    )
                )
            else:
                module.fail_json(
                    msg="Failed to create quota for username {0} on filesystem {1}. Error: {2}".format(
                        module.params["uname"],
                        module.params["name"],
                        get_error_message(res),
                    )
                )
    module.exit_json(changed=changed)


def update_quota(module, blade):
    """Upodate Filesystem User Quota"""
    changed = False
    versions = get_rest_api_version(blade)
    current_quota = get_quota(module, blade)
    quota = int(human_to_bytes(module.params["quota"]))
    if current_quota.quota != quota:
        changed = True
        if not module.check_mode:
            if module.params["uid"] is not None:
                if (
                    LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
                    and module.params["context"]
                ):
                    res = blade.patch_quotas_users(
                        file_system_names=[module.params["name"]],
                        uids=[module.params["uid"]],
                        quota=UserQuotaPatch(quota=quota),
                        context_names=[module.params["context"]],
                    )
                else:
                    res = blade.patch_quotas_users(
                        file_system_names=[module.params["name"]],
                        uids=[module.params["uid"]],
                        quota=UserQuotaPatch(quota=quota),
                    )
                if res.status_code != 200:
                    module.fail_json(
                        msg="Failed to update quota for UID {0} on filesystem {1}. Error: {2}".format(
                            module.params["uid"],
                            module.params["name"],
                            get_error_message(res),
                        )
                    )
            else:
                if (
                    LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
                    and module.params["context"]
                ):
                    res = blade.patch_quotas_users(
                        file_system_names=[module.params["name"]],
                        user_names=[module.params["uname"]],
                        quota=UserQuotaPatch(quota=quota),
                        context_names=[module.params["context"]],
                    )
                else:
                    res = blade.patch_quotas_users(
                        file_system_names=[module.params["name"]],
                        user_names=[module.params["uname"]],
                        quota=UserQuotaPatch(quota=quota),
                    )
                if res.status_code != 200:
                    module.fail_json(
                        msg="Failed to update quota for username {0} on filesystem {1}. Error: {2}".format(
                            module.params["uname"],
                            module.params["name"],
                            get_error_message(res),
                        )
                    )
    module.exit_json(changed=changed)


def delete_quota(module, blade):
    """Delete Filesystem User Quota"""
    changed = True
    versions = get_rest_api_version(blade)
    if not module.check_mode:
        if module.params["uid"] is not None:
            if (
                LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
                and module.params["context"]
            ):
                res = blade.delete_quotas_users(
                    file_system_names=[module.params["name"]],
                    uids=[module.params["uid"]],
                    context_names=[module.params["context"]],
                )
            else:
                res = blade.delete_quotas_users(
                    file_system_names=[module.params["name"]],
                    uids=[module.params["uid"]],
                )
        else:
            if (
                LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
                and module.params["context"]
            ):
                res = blade.delete_quotas_users(
                    file_system_names=[module.params["name"]],
                    user_names=[module.params["uname"]],
                    context_names=[module.params["context"]],
                )
            else:
                res = blade.delete_quotas_users(
                    file_system_names=[module.params["name"]],
                    user_names=[module.params["uname"]],
                )
        if res.status_code != 200:
            if module.params["uid"] is not None:
                module.fail_json(
                    msg="Failed to delete quota for UID {0} on filesystem {1}. Error: {2}".format(
                        module.params["uid"],
                        module.params["name"],
                        get_error_message(res),
                    )
                )
            else:
                module.fail_json(
                    msg="Failed to delete quota for username {0} on filesystem {1}. Error: {2}".format(
                        module.params["uname"],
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
            uid=dict(type="int"),
            uname=dict(type="str"),
            state=dict(default="present", choices=["present", "absent"]),
            quota=dict(type="str"),
            context=dict(type="str", default=""),
        )
    )

    mutually_exclusive = [["uid", "uname"]]
    required_one_of = [["uid", "uname"]]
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

    # No file system and no user has a name that is empty or holds a comma,
    # * or a control character: for state=absent its quota is absent, which
    # is settled before the array is contacted. Any other state is left alone.
    # The array drops an empty entry of a list of names, so a name with a
    # stray comma is that name: a removing task goes on with it.
    use_removed_object_name(module, ["name", "uname"])
    absent_unless_one_object_name(module, _named_objects(module))
    _check_name(module)
    _check_quota(module)
    state = module.params["state"]
    if state == "absent" and module.params["uname"] is not None:
        # The array ignores white space around a name. The filter that
        # selects the user compares the whole value, so the name goes
        # without it.
        module.params["uname"] = one_object_name(module.params["uname"])
    blade = get_system(module)
    versions = get_rest_api_version(blade)
    if (
        LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
        and not module.params["context"]
    ):
        # If no context is provided set the context to the local array name
        fleet_res = blade.get_fleets()
        if fleet_res.status_code == 200 and list(fleet_res.items):
            module.params["context"] = local_array_name(module, blade)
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
        update_quota(module, blade)
    elif state == "absent" and quota:
        delete_quota(module, blade)

    module.exit_json(changed=False)


if __name__ == "__main__":
    main()
