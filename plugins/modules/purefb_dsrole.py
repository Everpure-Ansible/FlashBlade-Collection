#!/usr/bin/python
# -*- coding: utf-8 -*-

# (c) 2018, Simon Dodsley (simon@everpuredata.com)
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
module: purefb_dsrole
version_added: '1.0.0'
short_description: Configure FlashBlade Management Directory Service Roles
description:
- Create, update or delete directory service role mappings. A mapping ties a
  directory service group to the management access policies, or the legacy
  role, that its members receive on the FlashBlade.
- The built-in mappings C(array_admin), C(ops_admin), C(readonly) and
  C(storage_admin) are updated in place and cleared, rather than deleted,
  with I(state=absent). A built-in mapping missing from the array is created.
- Any other I(name) is a custom mapping, which is created and deleted.
- Mappings are array-level objects. A mapping cannot be created in a realm,
  so the module refuses a realm-qualified I(name) (C(realm::name)) with
  I(state=present).
- With I(state=absent) a I(name) that no mapping can have reports no change
  and removes nothing. For a realm-qualified name that is all. For an empty
  name without I(role), a name of blanks only and a name with a comma or a
  C(*) the task also gives a warning. A task that removes reads one name with a
  comma before or after it, such as C(name,), as that name, as the array does.
- Access to a realm is granted by naming in I(policies) a management access
  policy whose rules are scoped to that realm, created with
  M(everpure.flashblade.purefb_mgmt_policy). Such a policy is an array-level
  object as well and is named without a realm prefix.
- Mappings are managed by an administrator with array-wide access. The array
  refuses an administrator whose access is limited to a realm the read of a
  mapping, so every task run as that administrator fails with the array's
  message.
- Requires FlashBlade REST API version 2.14 or later (Purity//FB 4.4.2+).
  I(policies) requires REST API version 2.19 or later (Purity//FB 4.6.1+).
author:
- Everpure Ansible Team (@sdodsley) <pure-ansible-team@everpuredata.com>
options:
  state:
    description:
    - Create or delete directory service role
    default: present
    type: str
    choices: [ absent, present ]
  name:
    description:
    - Name of the directory service role mapping.
    - Defaults to I(role), which addresses the built-in mapping of that name.
    - Mappings are array-level objects, so a realm-qualified name
      (C(realm::name)) is refused with I(state=present).
    - This is the name of one mapping. A name with a comma, which the array
      reads as a separator of names, is refused with I(state=present).
    - The name is matched without regard to letter case, as the array does,
      so a built-in mapping is recognised in any letter case.
    - One of I(name) or I(role) is required.
    type: str
    version_added: '1.30.0'
  role:
    description:
    - The legacy role granted by the mapping. Ensures the management access
      policy of the same name is attached to the mapping; other attached
      policies are left in place. Use I(policies) to set the exact policy
      set.
    - Below REST API version 2.19 the array replaces the mapping's single
      role instead.
    - Mutually exclusive with I(policies). One of I(role) or I(policies) is
      required with I(state=present).
    choices: [ array_admin, ops_admin, readonly, storage_admin ]
    type: str
  policies:
    description:
    - List of management access policy names granted by the mapping.
    - The mapping's policy set is reconciled to this list. Policies are
      attached before any are detached, and names are compared
      case-insensitively and without the blanks around them. At least one
      policy is required.
    - A policy whose rules are scoped to a realm grants access to that realm
      only. Management access policies are array-level objects, so every
      policy is named without a realm prefix and a realm-qualified name
      (C(realm::policy)) is refused.
    - Each policy is an entry of its own. An entry with a comma, which the
      array reads as a separator of names, is refused.
    - Requires REST API version 2.19 or later.
    - Mutually exclusive with I(role).
    type: list
    elements: str
    version_added: '1.30.0'
  group_base:
    description:
    - Specifies where the configured group is located in the directory
      tree. This field consists of Organizational Units (OUs) that combine
      with the base DN attribute and the configured group CNs to complete
      the full Distinguished Name of the groups. The group base should
      specify OU= for each OU and multiple OUs should be separated by commas.
      The order of OUs is important and should get larger in scope from left
      to right.
    - Each OU should not exceed 64 characters in length.
    - Compared case-insensitively with the array's value.
    type: str
  group:
    description:
    - Sets the common Name (CN) of the configured directory service group
      containing users for the FlashBlade. This name should be just the
      Common Name of the group without the CN= specifier.
    - Common Names should not exceed 64 characters in length.
    - Compared case-insensitively with the array's value.
    type: str
extends_documentation_fragment:
- everpure.flashblade.everpure.fb
"""

EXAMPLES = r"""
- name: Delete existing array_admin directory service role
  everpure.flashblade.purefb_dsrole:
    role: array_admin
    state: absent
    fb_url: 10.10.10.2
    api_token: e31060a7-21fc-e277-6240-25983c6c4592

- name: Create array_admin directory service role
  everpure.flashblade.purefb_dsrole:
    role: array_admin
    group_base: "OU=PureGroups,OU=SANManagers"
    group: pureadmins
    fb_url: 10.10.10.2
    api_token: e31060a7-21fc-e277-6240-25983c6c4592

- name: Update ops_admin directory service role
  everpure.flashblade.purefb_dsrole:
    role: ops_admin
    group_base: "OU=PureGroups"
    group: opsgroup
    fb_url: 10.10.10.2
    api_token: e31060a7-21fc-e277-6240-25983c6c4592

- name: Create a custom mapping granting two management access policies
  everpure.flashblade.purefb_dsrole:
    name: nfs-operators
    group_base: "OU=PureGroups"
    group: nfs-ops
    policies:
      - readonly
      - nfs_admins
    fb_url: 10.10.10.2
    api_token: e31060a7-21fc-e277-6240-25983c6c4592

- name: Create a custom mapping granting a legacy role
  everpure.flashblade.purefb_dsrole:
    name: auditors
    group_base: "OU=PureGroups"
    group: audit
    role: readonly
    fb_url: 10.10.10.2
    api_token: e31060a7-21fc-e277-6240-25983c6c4592

- name: Create a management access policy granting the admin role in realm1
  everpure.flashblade.purefb_mgmt_policy:
    name: realm1-admin
    rules:
      - role: admin
        scope:
          name: realm1
          resource_type: realms
    fb_url: 10.10.10.2
    api_token: e31060a7-21fc-e277-6240-25983c6c4592

- name: Create a custom mapping granting a group access to realm1 only
  everpure.flashblade.purefb_dsrole:
    name: realm1-admins
    group_base: "OU=PureGroups"
    group: realm1-admins
    policies:
      - realm1-admin
    fb_url: 10.10.10.2
    api_token: e31060a7-21fc-e277-6240-25983c6c4592

- name: Delete a custom mapping
  everpure.flashblade.purefb_dsrole:
    name: nfs-operators
    state: absent
    fb_url: 10.10.10.2
    api_token: e31060a7-21fc-e277-6240-25983c6c4592
"""

RETURN = r"""
"""


HAS_PYPURECLIENT = True
try:
    from pypureclient.flashblade import (
        DirectoryServiceRole,
        DirectoryServiceRolePost,
        ReferenceWritable,
    )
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

MIN_REQUIRED_API_VERSION = "2.14"
MIN_POLICIES_API_VERSION = "2.19"
BUILTIN_ROLES = ["array_admin", "ops_admin", "readonly", "storage_admin"]
EMPTY_NAME_MSG = (
    "name is empty and role is not set. Name the mapping with name, or "
    "address a built-in mapping with role."
)
NAME_LIST_MSG = (
    "Invalid name '{0}': a task manages one directory service role mapping. "
    "The array reads a comma in a name as a separator of names, so this "
    "name addresses more than one mapping. Use the exact name of one mapping."
)
POLICY_LIST_MSG = (
    "Invalid policy '{0}': the array reads a comma in a name as a separator "
    "of names. Give each management access policy as an entry of its own in "
    "policies."
)
REALM_NAME_MSG = (
    "Invalid name '{0}': directory service role mappings are array-level "
    "objects and their names cannot be realm-qualified (realm::name). Use an "
    "unqualified mapping name. To grant access to a realm, name in policies "
    "a management access policy whose rules are scoped to that realm."
)
REALM_POLICY_MSG = (
    "Invalid policy '{0}': management access policies are array-level "
    "objects, also when their rules are scoped to a realm, and are named "
    "without a realm prefix (realm::name). Use the unqualified policy name."
)
REALM_NAME_ABSENT_MSG = (
    "Directory service role mappings are array-level objects, so no mapping "
    "is named {0}. Nothing was removed."
)


def _refuse_name_lists(module):
    """Refuse a name the array reads as several names, before any request

    In a request the array reads a comma in a name as a separator of names.
    The lookup of such a mapping name returns every mapping named in it: the
    first would be taken for the mapping of the task, and a change of the
    group or of the policies would be applied to all of them. An entry of
    policies with a comma is read as several policies when it is attached
    to an existing mapping, so it never matches the policies the mapping
    reports. Neither kind of name can contain a comma. policies is only
    read for state=present.
    """
    name = module.params["name"]
    if "," in name:
        module.fail_json(msg=NAME_LIST_MSG.format(name))
    if module.params["state"] != "present":
        return
    for policy in module.params["policies"] or []:
        if "," in policy:
            module.fail_json(msg=POLICY_LIST_MSG.format(policy))


def _refuse_realm_names(module):
    """Refuse realm-qualified names the array never accepts, before any request

    Mappings and management access policies are array-level objects. The
    array's name rule rejects the realm separator in a new mapping's name
    with a message that does not mention realms, and answers a lookup of
    such a mapping or policy like any missing one. Left to the array, check
    mode would predict a change that cannot happen. policies is only read
    for state=present.

    With state=absent a realm-qualified mapping name is the name of a
    mapping that is not there, which is no change: the task ends here and
    nothing is read or removed.
    """
    name = module.params["name"]
    if "::" in name:
        if module.params["state"] == "absent":
            module.exit_json(changed=False, msg=REALM_NAME_ABSENT_MSG.format(name))
        module.fail_json(msg=REALM_NAME_MSG.format(name))
    if module.params["state"] != "present":
        return
    for policy in module.params["policies"] or []:
        if "::" in policy:
            module.fail_json(msg=REALM_POLICY_MSG.format(policy))


def _current_policy_names(mapping):
    """Return the management access policy names attached to a mapping.

    ``management_access_policies`` is reported from REST 2.19. Older arrays
    only report the legacy ``role``, which stands for the policy of the same
    name.
    """
    policies = getattr(mapping, "management_access_policies", None)
    if policies is not None:
        return [pol.name for pol in policies if getattr(pol, "name", None)]
    role_name = getattr(getattr(mapping, "role", None), "name", None)
    return [role_name] if role_name else []


def _policy_diff(current, desired):
    """Return (to_add, to_remove), comparing names as the array does.

    The array matches a policy name without regard to letter case or to
    blanks around it and reports the stored spelling. A policy the task
    lists in another case or with blanks around it is therefore the policy
    that is attached: it is not attached again and not detached.
    Additions use the requested spelling, removals the array's spelling.
    """
    current_by_key = {name.strip().lower(): name for name in current}
    desired_by_key = {}
    for name in desired:
        desired_by_key.setdefault(name.strip().lower(), name)
    to_add = [name for key, name in desired_by_key.items() if key not in current_by_key]
    to_remove = [
        name for key, name in current_by_key.items() if key not in desired_by_key
    ]
    return sorted(to_add), sorted(to_remove)


def _desired_policies(module):
    """The policy set the mapping should hold: policies, or the single role"""
    if module.params["policies"] is not None:
        return module.params["policies"]
    return [module.params["role"]]


def _dn_changed(current, requested):
    """True when a requested group or group_base differs from the array's.

    An omitted parameter is never compared. The array normalises the case
    of distinguished-name components, so the comparison ignores case.
    """
    if requested is None:
        return False
    return (current or "").lower() != requested.lower()


def _get_mapping(module, blade):
    """Return the mapping, or None when the array reports it missing.

    A missing name is a 400 whose message says the role does not exist;
    any other error is fatal.
    """
    name = module.params["name"]
    res = blade.get_directory_services_roles(names=[name])
    if res.status_code == 200:
        items = list(res.items)
        return items[0] if items else None
    error = get_error_message(res)
    if res.status_code == 400 and "does not exist" in str(error).lower():
        return None
    module.fail_json(
        msg="Fetch Directory Service Role {0} failed. Error: {1}".format(name, error)
    )


def _use_stored_name(module, mapping):
    """Address the mapping by the name the array reports for it.

    The array finds a mapping under any letter case of its name, but it
    answers a delete sent under another spelling than the stored one with
    success and deletes nothing. Every request after the lookup therefore
    uses the stored spelling.
    """
    module.params["name"] = getattr(mapping, "name", None) or module.params["name"]


def _patch_mapping(module, blade, body, action):
    res = blade.patch_directory_services_roles(
        names=[module.params["name"]], directory_service_roles=body
    )
    if res.status_code != 200:
        module.fail_json(
            msg="{0} Directory Service Role {1} failed. Error: {2}".format(
                action, module.params["name"], get_error_message(res)
            )
        )


def _reconcile_policies(module, blade, to_add, to_remove):
    """Attach the missing policies, then detach the surplus ones.

    Attaching first keeps at least one policy on the mapping throughout.
    """
    name = module.params["name"]
    if to_add:
        res = blade.post_management_access_policies_directory_services_roles(
            member_names=[name], policy_names=to_add
        )
        if res.status_code != 200:
            module.fail_json(
                msg="Attaching policies {0} to Directory Service Role {1} failed. "
                "Error: {2}".format(to_add, name, get_error_message(res))
            )
    if to_remove:
        res = blade.delete_management_access_policies_directory_services_roles(
            member_names=[name], policy_names=to_remove
        )
        if res.status_code != 200:
            module.fail_json(
                msg="Detaching policies {0} from Directory Service Role {1} failed. "
                "Error: {2}".format(to_remove, name, get_error_message(res))
            )


def update_mapping(module, blade, mapping, policies_supported):
    """Update Directory Service Role mapping"""
    dn_changed = _dn_changed(
        getattr(mapping, "group", None), module.params["group"]
    ) or _dn_changed(getattr(mapping, "group_base", None), module.params["group_base"])
    to_add, to_remove = _policy_diff(
        _current_policy_names(mapping), _desired_policies(module)
    )
    if module.params["policies"] is None and policies_supported:
        # role only ensures its policy is attached; other policies on the
        # mapping, e.g. attached with purefb_mgmt_role, are left in place.
        to_remove = []
    if not (dn_changed or to_add or to_remove):
        module.exit_json(changed=False)
    if module.check_mode:
        module.exit_json(changed=True)

    patch_kwargs = {}
    if dn_changed:
        patch_kwargs["group"] = module.params["group"]
        patch_kwargs["group_base"] = module.params["group_base"]
    if (to_add or to_remove) and not policies_supported:
        # Below REST 2.19 the policy set is only reachable through the
        # legacy role field, which replaces it with the named role.
        patch_kwargs["role"] = ReferenceWritable(name=module.params["role"])
    if patch_kwargs:
        _patch_mapping(module, blade, DirectoryServiceRole(**patch_kwargs), "Update")
    if (to_add or to_remove) and policies_supported:
        _reconcile_policies(module, blade, to_add, to_remove)
    module.exit_json(changed=True)


def delete_mapping(module, blade, mapping):
    """Delete a custom mapping, or clear the group of a built-in one"""
    name = module.params["name"]
    if name.lower() in BUILTIN_ROLES:
        if not (
            getattr(mapping, "group", None) or getattr(mapping, "group_base", None)
        ):
            module.exit_json(changed=False)
        if not module.check_mode:
            _patch_mapping(
                module, blade, DirectoryServiceRole(group_base="", group=""), "Delete"
            )
        module.exit_json(changed=True)
    if not module.check_mode:
        res = blade.delete_directory_services_roles(names=[name])
        if res.status_code != 200:
            module.fail_json(
                msg="Delete Directory Service Role {0} failed. Error: {1}".format(
                    name, get_error_message(res)
                )
            )
    module.exit_json(changed=True)


def create_mapping(module, blade, policies_supported):
    """Create Directory Service Role mapping"""
    if not module.check_mode:
        body = {
            "group": module.params["group"],
            "group_base": module.params["group_base"],
        }
        if policies_supported:
            body["management_access_policies"] = [
                ReferenceWritable(name=policy) for policy in _desired_policies(module)
            ]
        else:
            body["role"] = ReferenceWritable(name=module.params["role"])
        res = blade.post_directory_services_roles(
            names=[module.params["name"]],
            directory_service_roles=DirectoryServiceRolePost(**body),
        )
        if res.status_code != 200:
            module.fail_json(
                msg="Create Directory Service Role {0} failed. Error: {1}".format(
                    module.params["name"], get_error_message(res)
                )
            )
    module.exit_json(changed=True)


def main():
    argument_spec = purefb_argument_spec()
    argument_spec.update(
        dict(
            name=dict(type="str"),
            role=dict(type="str", choices=BUILTIN_ROLES),
            policies=dict(type="list", elements="str"),
            state=dict(type="str", default="present", choices=["absent", "present"]),
            group_base=dict(type="str"),
            group=dict(type="str"),
        )
    )

    module = AnsibleModule(
        argument_spec,
        required_together=[["group", "group_base"]],
        required_one_of=[["name", "role"]],
        mutually_exclusive=[["role", "policies"]],
        required_if=[["state", "present", ["role", "policies"], True]],
        supports_check_mode=True,
    )

    if not HAS_PYPURECLIENT:
        module.fail_json(msg="py-pure-client sdk is required for this module")

    # A removing task for a name that no mapping can have is settled here:
    # nothing is there to remove, and nothing is read. An empty name stands
    # for the built-in mapping of role when role is given.
    absent_unless_one_object_name(
        module, ["name"], skip_empty=bool(module.params["role"])
    )
    if not module.params["name"]:
        module.params["name"] = module.params["role"]
    if not module.params["name"]:
        module.fail_json(msg=EMPTY_NAME_MSG)
    state = module.params["state"]
    if state == "present" and module.params["policies"] == []:
        module.fail_json(msg="policies must name at least one management access policy")
    _refuse_name_lists(module)
    _refuse_realm_names(module)

    blade = get_system(module)
    api_version = get_rest_api_version(blade)
    if LooseVersion(MIN_REQUIRED_API_VERSION) > LooseVersion(api_version):
        module.fail_json(
            msg=(
                "FlashBlade REST version not supported. "
                "Minimum version required: {0} (Purity//FB 4.4.2+)"
            ).format(MIN_REQUIRED_API_VERSION)
        )
    policies_supported = LooseVersion(MIN_POLICIES_API_VERSION) <= LooseVersion(
        api_version
    )
    if (
        state == "present"
        and module.params["policies"] is not None
        and not policies_supported
    ):
        # policies is only read for state=present.
        module.fail_json(
            msg=(
                "policies requires FlashBlade REST version {0} or later "
                "(Purity//FB 4.6.1+)"
            ).format(MIN_POLICIES_API_VERSION)
        )

    mapping = _get_mapping(module, blade)
    if mapping is not None:
        _use_stored_name(module, mapping)
    if state == "absent":
        if mapping is None:
            module.exit_json(changed=False)
        delete_mapping(module, blade, mapping)
    elif mapping is None:
        create_mapping(module, blade, policies_supported)
    else:
        update_mapping(module, blade, mapping, policies_supported)


if __name__ == "__main__":
    main()
