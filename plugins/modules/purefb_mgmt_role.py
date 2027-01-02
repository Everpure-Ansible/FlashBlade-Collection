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

DOCUMENTATION = r"""
---
module: purefb_mgmt_role
version_added: '1.28.0'
short_description: Manage FlashBlade custom management roles, permissions, and policy attachment
description:
- Manage FlashBlade Management Access Roles and the permissions they grant
  (I(object=role)).
- Attach or detach management access policies to a local admin
  (I(object=admin_attach)) or to a directory-service role mapping
  (I(object=ds_attach)).
- Policies and their rules are managed by
  M(everpure.flashblade.purefb_mgmt_policy).
- Roles, local admins, directory-service role mappings and management access
  policies are array-level objects and are named without a realm prefix. Access
  to a realm comes from the rules of a policy. A rule with the scope type
  C(realms) grants its role, built-in or custom, in that realm to every admin
  and role mapping the policy is attached to. An admin that holds only such
  policies is limited to those realms.
- An administrator who is limited to a realm cannot read roles, role mappings
  or policy attachments, so run this module as an administrator with
  array-wide access. A read that the array refuses fails the task with the
  message of the array.
- API-client policy attachment is not covered here. Policies are fixed when
  the client is created via the I(access_policies) option of
  M(everpure.flashblade.purefb_apiclient) and cannot be changed afterwards.
author:
- Everpure Ansible Team (@avk) <pure-ansible-team@everpuredata.com>
options:
  object:
    description:
    - What the module operates on.
    - C(role) manages a custom role and its permissions.
    - C(admin_attach) attaches or detaches policies on a local admin.
    - C(ds_attach) attaches or detaches policies on a directory-service role
      mapping.
    type: str
    required: true
    choices: [ role, admin_attach, ds_attach ]
  state:
    description:
    - For I(object=role), whether the role should exist.
    - A role that a rule of any management access policy still grants is not
      deleted. The task fails until the rule is removed with
      M(everpure.flashblade.purefb_mgmt_policy).
    - For attachment modes, whether the listed policies should be attached
      (C(present)) or detached (C(absent)). Other policies on the subject
      are untouched.
    - Detaching from a subject that does not exist is a no-op; attaching
      to one fails.
    - I(state=absent) reports no change for what is not there or cannot be
      there. That is a role, an admin or a role mapping that does not exist,
      a name that is empty or holds a comma or a C(*), which is reported
      with a warning, and an array that has no custom roles or no management
      access policies. Nothing is removed. A task that removes reads one name
      with a comma before or after it, such as C(name,), as that name, as the
      array does.
    default: present
    choices: [ absent, present ]
    type: str
  name:
    description:
    - Name of the custom role. Required for I(object=role).
    - Maximum 63 characters. Cannot begin with an underscore (reserved).
    - The array matches role names without regard to letter case.
    - This is the name of one role. A name that holds a comma or a C(*),
      which the array reads as a list of names or as a pattern, is refused
      with I(state=present).
    - Roles are array-level objects. The array does not accept a realm
      prefix (C(realm::name)) in a role name. To use a custom role in a
      realm, grant it in a rule with the scope type C(realms) in
      M(everpure.flashblade.purefb_mgmt_policy).
    type: str
  description:
    description:
    - Free-form description of the role. Applied at creation time only;
      the FlashBlade REST API does not support editing a role's description.
    type: str
  permissions:
    description:
    - Declarative list of permissions on the role. Setting this list adds
      missing entries and removes any not listed. Identity key is
      I(resource); changing I(actions) on an existing resource is a PATCH.
    - Permissions that the list leaves out are removed first. Then the
      missing ones are added and the actions of the others are changed, so
      the role gains nothing while it still holds a permission the list
      leaves out. A task that the array refuses part-way, for example for
      a I(resource) it does not know, leaves the role without the
      permissions already removed and without those not yet added.
    - Omit (or set to C(null)) to leave the current permission list
      untouched.
    - Provide an empty list to remove every permission from the role.
    - Built-in (Pure-defined) roles cannot be modified; supplying this
      option for one fails. Omit it to use the task as a bare existence
      check on a built-in role.
    - Only meaningful with I(object=role).
    type: list
    elements: dict
    suboptions:
      resource:
        description:
        - Target API resource. Accepted as either the short name (e.g.
          C(file-system-snapshots)) or the fully-qualified form
          (e.g. C(purestorage.com/v2/file-system-snapshots)).
        - Compared with the permissions the role holds without regard to
          letter case. Blanks around it are ignored.
        type: str
        required: true
      actions:
        description:
        - Allowed verbs on the resource. Any subset of C(get), C(post),
          C(patch), C(delete), or the special value C(all).
        - C(all) cannot be combined with specific verbs.
        - Duplicates are rejected.
        - The array stores C(all) as a grant distinct from the four
          explicit verbs, even though the effective access is identical
          today. Re-declaring an existing permission in the other spelling
          is a real state change and reports C(changed=true).
        - C(all) is forward-compatible - verbs added by future Purity
          releases are included automatically, while an enumerated list
          stays frozen at the verbs listed.
        type: list
        elements: str
        required: true
  admin:
    description:
    - Name of the local admin whose policy list should be reconciled.
    - Required for I(object=admin_attach).
    - Admins are array-level objects, named without a realm prefix.
    - This is the name of one admin. A name that holds a comma or a C(*),
      which the array reads as a list of names or as a pattern, is refused
      with I(state=present).
    - The array refuses policy changes on built-in users (such as
      C(pureuser)); use a local admin created by
      M(everpure.flashblade.purefb_user).
    type: str
  ds_role:
    description:
    - Name of the directory-service role mapping whose policy list should
      be reconciled.
    - Required for I(object=ds_attach).
    - Role mappings are array-level objects, named without a realm prefix.
    - This is the name of one role mapping. A comma-separated list of names
      is refused with I(state=present).
    type: str
  policies:
    description:
    - List of management access policy names to attach (with I(state=present))
      or detach (with I(state=absent)) from the subject.
    - Names are matched against the attached policies case-insensitively.
    - An entry is read as the array reads it. A comma separates names, so
      an entry that holds one names several policies, and blanks around a
      name are ignored.
    - A name that holds a C(*), which the array reads as a pattern, is the
      name of no policy. With I(state=present) it is refused. With
      I(state=absent) it is left out with a warning and nothing is detached
      for it.
    - A policy whose rules are scoped to a realm is itself an array-level
      object and is named without a realm prefix.
    - A policy to attach must exist. One that the array does not have fails
      the task before anything is attached. In check mode, where an earlier
      task has not created the policy yet, the task reports the change with
      a warning that names the policy.
    - Required for I(object=admin_attach) and I(object=ds_attach).
    type: list
    elements: str
  context:
    description:
    - Name of fleet member on which to perform the operation.
    - This requires the array receiving the request is a member of a fleet
      and the context name to be a member of the same fleet.
    - Not supported with I(object=ds_attach), which fails when it is set. The
      REST API offers no fleet context for directory-service role mappings.
    type: str
    default: ""
extends_documentation_fragment:
- everpure.flashblade.everpure.fb
"""

EXAMPLES = r"""
- name: Create a custom role with one permission
  everpure.flashblade.purefb_mgmt_role:
    object: role
    name: backup-operator
    description: Manages file system snapshots and restores in a realm
    permissions:
      - resource: file-system-snapshots
        actions: [get, post, patch, delete]
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Grant the custom role in a realm with a rule of a management access policy
  everpure.flashblade.purefb_mgmt_policy:
    name: tenant-a-ops
    rules:
      - role: backup-operator
        scope:
          name: tenant-a
          resource_type: realms
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Grant a role read-only on a second resource, remove any other permissions
  everpure.flashblade.purefb_mgmt_role:
    object: role
    name: backup-operator
    permissions:
      - resource: file-system-snapshots
        actions: [get]
      - resource: file-systems
        actions: [get]
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Delete a custom role (fails while a policy rule still grants it)
  everpure.flashblade.purefb_mgmt_role:
    object: role
    name: backup-operator
    state: absent
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Attach the realm-scoped policy to a local admin (the policy name has no realm prefix)
  everpure.flashblade.purefb_mgmt_role:
    object: admin_attach
    admin: svc-automation
    policies: [tenant-a-ops]
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Detach policies from a DS role mapping
  everpure.flashblade.purefb_mgmt_role:
    object: ds_attach
    ds_role: tenant-a-admins
    policies: [tenant-a-ops, tenant-a-readonly]
    state: absent
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641
"""

RETURN = r"""
"""

HAS_PYPURECLIENT = True
try:
    from pypureclient.flashblade import (
        ManagementAccessPolicyRolePost,
        ManagementAccessPolicyRolePermissionPatch,
        ManagementAccessPolicyRolePermissionPost,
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
    context_not_in_fleet,
    drop_unless_one_object_name,
    get_error_message,
    get_rest_api_version,
    one_object_name,
)
from ansible_collections.everpure.flashblade.plugins.module_utils.version import (
    LooseVersion,
)

MIN_ATTACH_API_VERSION = "2.19"
MIN_ROLE_API_VERSION = "2.26"
CONTEXT_API_VERSION = "2.17"
RESOURCE_PREFIX = "purestorage.com/v2/"
VALID_VERB_SET = frozenset(["get", "post", "patch", "delete"])


def _ctx(module, api_version):
    if not module.params.get("context"):
        return {}
    if LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version):
        return {"context_names": [module.params["context"]]}
    return {}


def _normalize_resource(resource):
    """Accept both short and fully-qualified resource names.

    Blanks around the resource are dropped: the array refuses a resource
    that holds them. The letter case of the task is kept.
    """
    resource = str(resource).strip()
    if resource.lower().startswith(RESOURCE_PREFIX):
        return resource
    return RESOURCE_PREFIX + resource


def _resource_key(resource):
    """Key the resource of a permission is compared by.

    The array takes a resource in any letter case and stores the
    fully-qualified form in lower case. A resource that a task writes in
    another letter case, with blanks around it or in the short form is the
    same resource.
    """
    return _normalize_resource(resource).lower()


def _normalize_actions(module, actions):
    """Lowercase, dedupe, validate. Returns a sorted list for comparison."""
    seen = []
    for verb in actions:
        v = verb.lower()
        if v in seen:
            module.fail_json(msg="Duplicate action {0} in permission".format(verb))
        seen.append(v)
    if "all" in seen and len(seen) > 1:
        module.fail_json(msg="Action 'all' cannot be combined with specific verbs")
    if "all" not in seen:
        invalid = [v for v in seen if v not in VALID_VERB_SET]
        if invalid:
            module.fail_json(
                msg="Invalid action(s) {0}; allowed: get, post, patch, delete, all".format(
                    invalid
                )
            )
    return sorted(seen)


def _validate_role_name(module, name):
    if len(name) > 63:
        module.fail_json(msg="Role name must be 63 characters or fewer")
    if name.startswith("_"):
        module.fail_json(msg="Role names beginning with '_' are reserved")
    if "," in name or "*" in name:
        # The array reads a comma as a separator of names and * as a pattern
        # and answers the lookup with every role that matches. Only the first
        # of them would be checked (built-in, granted by a policy rule) while
        # the delete addresses them all. No role name holds either character.
        module.fail_json(
            msg=(
                "Role name {0} must be the name of one role: the array reads "
                "a comma as a separator of names and * as a pattern."
            ).format(name)
        )


def _read_named(module, res, what):
    """Return the items of a GET by name, [] when the name does not exist.

    The array answers a GET for an unknown name with a 400 whose message
    ends "does not exist.", so only that message reads as absent. Any
    other failure (a read the array refuses, a context that is not a fleet
    member) fails the task with the array's message instead of
    masquerading as a missing object, which would let state=absent report
    ok and state=present attempt a create or report a missing subject. A
    context that names no array of the fleet is reported as such.
    """
    if res.status_code == 200:
        return list(res.items)
    error = get_error_message(res)
    if "does not exist" in str(error).lower():
        return []
    module.fail_json(
        msg=context_not_in_fleet(res, module.params.get("context"))
        or "Failed to read {0}. Error: {1}".format(what, error)
    )
    return []


def _get_role(module, blade, ctx_kwargs):
    """Return the role called I(name), or None when it does not exist."""
    items = _read_named(
        module,
        blade.get_management_access_policies_roles(
            names=[module.params["name"]], **ctx_kwargs
        ),
        "role {0}".format(module.params["name"]),
    )
    return items[0] if items else None


def _get_permissions(module, blade, ctx_kwargs):
    res = blade.get_management_access_policies_roles_permissions(
        role_names=[module.params["name"]], **ctx_kwargs
    )
    if res.status_code != 200:
        module.fail_json(
            msg="Failed to list permissions for role {0}. Error: {1}".format(
                module.params["name"], get_error_message(res)
            )
        )
    return list(res.items)


def _role_referenced_by_rule(module, blade, role, ctx_kwargs):
    """Return True if any policy has a rule granting I(role).

    I(role) is the role object the array returned. The array matches names
    without regard to letter case and returns the stored spelling, so a
    rule's role reference is compared by id and by lower-cased name with
    the stored role, never with the spelling used in the task. A rule
    listing that the array does not answer fails the task: the role is not
    deleted on the strength of a guard that could not be evaluated.
    """
    res = blade.get_management_access_policies_rules(**ctx_kwargs)
    if res.status_code != 200:
        module.fail_json(
            msg=(
                "Failed to list management access policy rules to check "
                "whether role {0} is in use. Error: {1}"
            ).format(module.params["name"], get_error_message(res))
        )
        return True
    role_id = getattr(role, "id", None)
    role_name = str(getattr(role, "name", None) or module.params["name"]).lower()
    for rule in list(res.items):
        ref = getattr(rule, "role", None)
        if ref is None:
            continue
        if role_id and getattr(ref, "id", None) == role_id:
            return True
        if str(getattr(ref, "name", None) or "").lower() == role_name:
            return True
    return False


def _stored_name(item, name):
    """The name of an object as the array returned it, for a removal.

    The array finds an object without regard to letter case and to blanks
    around the name, so the name of the task can differ from the stored one.
    ``name`` is returned for an item that carries no name.
    """
    stored = getattr(item, "name", None)
    if isinstance(stored, str) and stored:
        return stored
    return name


def _delete_role(module, blade, ctx_kwargs, existing):
    """Guarded delete of ``existing``, the role the array returned, under
    the name the array stores."""
    if getattr(existing, "pure_defined", False):
        module.fail_json(
            msg="Built-in role {0} cannot be deleted".format(module.params["name"])
        )
    if _role_referenced_by_rule(module, blade, existing, ctx_kwargs):
        module.fail_json(
            msg=(
                "Role {0} is referenced by one or more policy rules. Remove "
                "the referencing rules first (see purefb_mgmt_policy)."
            ).format(module.params["name"])
        )
    if not module.check_mode:
        res = blade.delete_management_access_policies_roles(
            names=[_stored_name(existing, module.params["name"])], **ctx_kwargs
        )
        if res.status_code != 200:
            module.fail_json(
                msg="Failed to delete role {0}. Error: {1}".format(
                    module.params["name"], get_error_message(res)
                )
            )
    module.exit_json(changed=True)


def _create_role(module, blade, ctx_kwargs):
    # Validate every permission before any mutating call so a rejected
    # create leaves nothing behind on the array.
    validated = []
    seen_resources = set()
    for perm in module.params["permissions"] or []:
        actions = _normalize_actions(module, perm["actions"])
        resource = _normalize_resource(perm["resource"])
        # One resource in two spellings is the same resource, as for the
        # permissions of an existing role.
        if _resource_key(resource) in seen_resources:
            module.fail_json(
                msg="Duplicate resource {0} in permissions".format(resource)
            )
        seen_resources.add(_resource_key(resource))
        validated.append((resource, actions))

    if module.check_mode:
        module.exit_json(changed=True)

    body_kwargs = {}
    if module.params["description"] is not None:
        body_kwargs["description"] = module.params["description"]
    role_post = ManagementAccessPolicyRolePost(**body_kwargs)
    res = blade.post_management_access_policies_roles(
        names=[module.params["name"]], role=role_post, **ctx_kwargs
    )
    if res.status_code != 200:
        module.fail_json(
            msg="Failed to create role {0}. Error: {1}".format(
                module.params["name"], get_error_message(res)
            )
        )

    for resource, actions in validated:
        res = blade.post_management_access_policies_roles_permissions(
            permission=ManagementAccessPolicyRolePermissionPost(
                actions=actions, resource=resource
            ),
            role_names=[module.params["name"]],
            **ctx_kwargs,
        )
        if res.status_code != 200:
            module.fail_json(
                msg=(
                    "Failed to add permission on {0} to role {1}. " "Error: {2}"
                ).format(resource, module.params["name"], get_error_message(res))
            )

    module.exit_json(changed=True)


def _reconcile_permissions(module, blade, ctx_kwargs):
    """Diff desired permissions against actual. Returns True if changed."""
    desired = module.params["permissions"]
    if desired is None:
        return False

    # Keyed by _resource_key(): the permission a task lists in another
    # letter case or with blanks around the resource is the one the role
    # holds. A permission to add is sent in the letter case of the task.
    desired_by_key = {}
    for perm in desired:
        resource = _normalize_resource(perm["resource"])
        actions = _normalize_actions(module, perm["actions"])
        key = _resource_key(perm["resource"])
        if key in desired_by_key:
            module.fail_json(
                msg="Duplicate resource {0} in permissions".format(resource)
            )
        desired_by_key[key] = (resource, actions)

    current = _get_permissions(module, blade, ctx_kwargs)
    current_by_key = {_resource_key(perm.resource): perm for perm in current}

    to_remove = sorted(set(current_by_key) - set(desired_by_key))
    to_add = sorted(set(desired_by_key) - set(current_by_key))
    to_patch = []
    for key in sorted(set(desired_by_key) & set(current_by_key)):
        current_actions = sorted(
            [a.lower() for a in list(current_by_key[key].actions or [])]
        )
        if current_actions != desired_by_key[key][1]:
            to_patch.append(key)

    if not to_remove and not to_add and not to_patch:
        return False

    if module.check_mode:
        return True

    # Remove before adding and updating: at every point the role holds
    # either no more than it held or no more than the list names, so a task
    # that the array refuses part-way never leaves it with the permissions
    # of both lists. The actions of a held permission are changed last. A
    # held permission that the task lists in another spelling is neither
    # removed nor added: it is the same permission.
    for key in to_remove:
        perm_name = current_by_key[key].name
        res = blade.delete_management_access_policies_roles_permissions(
            names=[perm_name],
            **ctx_kwargs,
        )
        if res.status_code != 200:
            module.fail_json(
                msg=(
                    "Failed to remove permission {0} from role {1}. Error: {2}"
                ).format(perm_name, module.params["name"], get_error_message(res))
            )

    for key in to_add:
        resource, actions = desired_by_key[key]
        res = blade.post_management_access_policies_roles_permissions(
            permission=ManagementAccessPolicyRolePermissionPost(
                actions=actions, resource=resource
            ),
            role_names=[module.params["name"]],
            **ctx_kwargs,
        )
        if res.status_code != 200:
            module.fail_json(
                msg=("Failed to add permission on {0} to role {1}. Error: {2}").format(
                    resource, module.params["name"], get_error_message(res)
                )
            )

    for key in to_patch:
        perm_name = current_by_key[key].name
        res = blade.patch_management_access_policies_roles_permissions(
            permission=ManagementAccessPolicyRolePermissionPatch(
                actions=desired_by_key[key][1]
            ),
            names=[perm_name],
            **ctx_kwargs,
        )
        if res.status_code != 200:
            module.fail_json(
                msg=("Failed to update permission {0} on role {1}. Error: {2}").format(
                    perm_name, module.params["name"], get_error_message(res)
                )
            )

    return True


def _handle_role(module, blade, api_version, ctx_kwargs):
    state = module.params["state"]
    if LooseVersion(MIN_ROLE_API_VERSION) > LooseVersion(api_version):
        if state == "absent" and not module.params.get("context"):
            # An array without custom roles holds none to remove. With a
            # context the role would be on another array, which cannot be
            # asked through this one.
            module.exit_json(changed=False)
        module.fail_json(
            msg=(
                "FlashBlade REST version {0} does not support custom roles "
                "and permissions (requires {1}+)."
            ).format(api_version, MIN_ROLE_API_VERSION)
        )
    # The rules for the name of a new role are checked for state=present
    # only. For a removal a name the array would not accept reads as a role
    # that does not exist.
    if state == "present":
        _validate_role_name(module, module.params["name"])
    elif one_object_name(module.params["name"]) is None:
        # A name that is not the name of one role names no role to remove.
        # main() settles this with a warning before the array is contacted.
        # It is repeated here so that such a name is never read: the array
        # would answer it with every role of a list or pattern.
        module.exit_json(changed=False)

    existing = _get_role(module, blade, ctx_kwargs)

    if state == "absent":
        if existing is None:
            module.exit_json(changed=False)
        _delete_role(module, blade, ctx_kwargs, existing)
    else:
        if existing is None:
            _create_role(module, blade, ctx_kwargs)
        else:
            # Guard the mutation only: a bare existence check (no
            # permissions supplied) on a built-in role stays a no-op.
            if module.params["permissions"] is not None and getattr(
                existing, "pure_defined", False
            ):
                module.fail_json(
                    msg="Built-in role {0} cannot be modified".format(
                        module.params["name"]
                    )
                )
            changed = _reconcile_permissions(module, blade, ctx_kwargs)
            module.exit_json(changed=changed)


def _current_attached_policy_names(module, blade, kind, ctx_kwargs, subject=None):
    """Return the names of the policies attached to the subject.

    ``subject`` is the subject as the array stores it, when the caller has
    read it. The policies are read under the name of the task otherwise.
    """
    if kind == "admin":
        subject = subject or module.params["admin"]
        res = blade.get_management_access_policies_admins(
            member_names=[subject], **ctx_kwargs
        )
    else:
        subject = subject or module.params["ds_role"]
        res = blade.get_management_access_policies_directory_services_roles(
            member_names=[subject], **ctx_kwargs
        )
    if res.status_code != 200:
        module.fail_json(
            msg="Failed to list policies attached to {0} {1}. Error: {2}".format(
                kind, subject, get_error_message(res)
            )
        )
    names = set()
    for mapping in list(res.items):
        pol = getattr(mapping, "policy", None)
        if pol is not None and getattr(pol, "name", None):
            names.add(pol.name)
    return names


def _read_subject(module, blade, kind, ctx_kwargs):
    """Return the attach subject (admin or ds_role) as the array returned
    it, in a list, or an empty list when it does not exist.

    Only the array's "does not exist" reads as a missing subject; a read
    that fails for any other reason fails the task (see _read_named).
    """
    if kind == "admin":
        subject = module.params["admin"]
        res = blade.get_admins(names=[subject], **ctx_kwargs)
    else:
        subject = module.params["ds_role"]
        res = blade.get_directory_services_roles(names=[subject], **ctx_kwargs)
    return _read_named(module, res, "{0} {1}".format(kind, subject))


def _subject_exists(module, blade, kind, ctx_kwargs):
    """Return True if the attach subject (admin or ds_role) exists."""
    return bool(_read_subject(module, blade, kind, ctx_kwargs))


def _policy_names(module):
    """Return the policies of the task, one name each, as the array reads them.

    The array reads a comma in a policy name as a separator of names,
    ignores blanks around a name and skips an empty name. An entry sent as
    it is written would be attached under the names the array reads in it
    and then never match the policies the subject holds: a second attach is
    refused by the array and a detach finds nothing to do. So an entry is
    read here as the array reads it.
    """
    names = []
    for entry in module.params["policies"] or []:
        for name in entry.split(","):
            if name.strip():
                names.append(name.strip())
    return names


def _end_removal_of_no_name(module):
    """End a removing task that names nothing that can be there.

    No role, admin or role mapping has a name that is empty or holds a comma
    or *, so for state=absent such a role is absent and such a subject holds
    no policy. An entry of policies is read as _policy_names() reads it, so
    a comma separates names there. A name among them that holds a * is the
    name of no policy and is left out, and a task that is left with no
    policy to detach has nothing to do. The task alone decides this, so it
    is settled before the array is contacted, with one warning that shows
    the value.
    """
    obj = module.params["object"]
    subject = {"role": "name", "admin_attach": "admin", "ds_attach": "ds_role"}[obj]
    absent_unless_one_object_name(module, [subject])
    if obj == "role" or module.params["state"] != "absent":
        return
    names = drop_unless_one_object_name(
        module, "policies", values=_policy_names(module)
    )
    if not names:
        module.exit_json(changed=False)


def _refuse_pattern_to_attach(module):
    """Fail an attach that names a policy with a *.

    The array reads * in a policy name as a pattern. No policy has such a
    name, so an attach of it can only fail or reach policies the task does
    not name, and with them access the task does not name. It is refused
    before the array is contacted, so check mode and the real run agree.
    """
    if module.params["object"] == "role" or module.params["state"] != "present":
        return
    for name in _policy_names(module):
        if "*" in name:
            module.fail_json(
                msg=(
                    "policies entry {0} must be the name of one management "
                    "access policy: the array reads * as a pattern."
                ).format(name)
            )


def _check_policies_exist(module, blade, ctx_kwargs, kind, names):
    """Settle an attach of a policy that the array does not have.

    The array refuses such an attach, but only once it is sent. Each policy
    to attach is read by its name first. In a real run a policy that does
    not exist fails the task before anything is sent, so no policy of the
    task is attached.

    In check mode nothing fails: an earlier task of the same run may be
    the one that creates the policy, and it has created nothing. The task
    reports the change it would make, with one warning that names every
    policy the array does not have.

    Only a definite answer counts. A read that is refused or fails says
    nothing about the policy and leaves the decision to the array.
    """
    subject = module.params["admin"] if kind == "admin" else module.params["ds_role"]
    missing = []
    for name in names:
        res = blade.get_management_access_policies(names=[name], **ctx_kwargs)
        if res.status_code == 200:
            absent = not list(res.items)
        else:
            absent = "does not exist" in str(get_error_message(res)).lower()
        if not absent:
            continue
        if not module.check_mode:
            module.fail_json(
                msg=(
                    "Cannot attach management access policy {0} to {1} {2}: "
                    "the policy does not exist."
                ).format(name, kind, subject)
            )
        missing.append(name)
    if len(missing) == 1:
        module.warn(
            "Management access policy {0} does not exist. The attach to {1} "
            "{2} fails in a real run unless the policy exists by then.".format(
                missing[0], kind, subject
            )
        )
    elif missing:
        module.warn(
            "Management access policies {0} do not exist. The attach to {1} "
            "{2} fails in a real run unless they exist by then.".format(
                ", ".join(missing), kind, subject
            )
        )


def _handle_attach(module, blade, api_version, ctx_kwargs, kind):
    if LooseVersion(MIN_ATTACH_API_VERSION) > LooseVersion(api_version):
        if module.params["state"] == "absent" and not module.params.get("context"):
            # An array without management access policies has none attached
            # to anything. With a context the subject would be on another
            # array, which cannot be asked through this one.
            module.exit_json(changed=False)
        module.fail_json(
            msg=(
                "FlashBlade REST version {0} does not support management "
                "access policy attachment (requires {1}+)."
            ).format(api_version, MIN_ATTACH_API_VERSION)
        )

    subject = module.params["admin"] if kind == "admin" else module.params["ds_role"]
    if kind == "ds_role" and ctx_kwargs:
        # No call that reads or changes a role mapping or its policies takes
        # a fleet context, so the task cannot be run on another fleet member.
        module.fail_json(
            msg=(
                "context is not supported with object=ds_attach: the REST API "
                "offers no fleet context for directory-service role mappings."
            )
        )
    if subject and "," in subject:
        # The array reads a comma as a separator of names. The policies of
        # every subject on such a list are read as one set, so a policy that
        # one of them holds would count as attached to all of them.
        module.fail_json(
            msg=(
                "{0} {1} must be the name of one {2}: the array reads a comma "
                "as a separator of names."
            ).format(kind, subject, "admin" if kind == "admin" else "role mapping")
        )
    if kind == "admin" and subject and "*" in subject:
        # The array reads * in an admin name as a pattern and answers the
        # lookup with every admin that matches, while the policies of a
        # pattern cannot be read. No admin name holds the character.
        module.fail_json(
            msg=(
                "admin {0} must be the name of one admin: the array reads * "
                "as a pattern."
            ).format(subject)
        )

    state = module.params["state"]
    policies = _policy_names(module)
    if state == "present" and module.params["policies"] and not policies:
        # The array answers a request that names no policy with "Missing or
        # invalid parameter."
        module.fail_json(
            msg="policies names no management access policy: every entry is empty."
        )
    found = _read_subject(module, blade, kind, ctx_kwargs)
    if not found:
        # A missing subject trivially satisfies state=absent: nothing can
        # be attached to it, so detaching is an idempotent no-op.
        if state == "absent":
            module.exit_json(changed=False)
        subject = (
            module.params["admin"] if kind == "admin" else module.params["ds_role"]
        )
        module.fail_json(msg="{0} {1} does not exist".format(kind, subject))
    # Policies are detached from the subject under the name the array
    # stores, whatever the letter case of the task. An attach is sent as
    # the task names the subject.
    stored_subject = None
    if state == "absent":
        stored_subject = _stored_name(found[0], subject)
    current = _current_attached_policy_names(
        module, blade, kind, ctx_kwargs, stored_subject
    )
    # Policy names are case-insensitive, case-preserving on the array, so
    # diff on a lowercased key. Detach uses the array's canonical spelling.
    current_by_key = {name.lower(): name for name in current}
    requested_by_key = {}
    for name in policies:
        requested_by_key.setdefault(name.lower(), name)

    if state == "present":
        to_add = [
            name for key, name in requested_by_key.items() if key not in current_by_key
        ]
        to_remove = []
    else:
        to_add = []
        to_remove = [
            current_by_key[key] for key in requested_by_key if key in current_by_key
        ]

    if not to_add and not to_remove:
        module.exit_json(changed=False)
    _check_policies_exist(module, blade, ctx_kwargs, kind, sorted(to_add))
    if module.check_mode:
        module.exit_json(changed=True)

    if kind == "admin":
        subject = module.params["admin"]
        add_fn = blade.post_management_access_policies_admins
        del_fn = blade.delete_management_access_policies_admins
    else:
        subject = module.params["ds_role"]
        add_fn = blade.post_management_access_policies_directory_services_roles
        del_fn = blade.delete_management_access_policies_directory_services_roles

    if to_add:
        res = add_fn(
            member_names=[subject],
            policy_names=sorted(to_add),
            **ctx_kwargs,
        )
        if res.status_code != 200:
            module.fail_json(
                msg="Failed to attach policies {0} to {1} {2}. Error: {3}".format(
                    sorted(to_add), kind, subject, get_error_message(res)
                )
            )
    if to_remove:
        res = del_fn(
            member_names=[stored_subject or subject],
            policy_names=sorted(to_remove),
            **ctx_kwargs,
        )
        if res.status_code != 200:
            module.fail_json(
                msg="Failed to detach policies {0} from {1} {2}. Error: {3}".format(
                    sorted(to_remove), kind, subject, get_error_message(res)
                )
            )

    module.exit_json(changed=True)


def main():
    argument_spec = purefb_argument_spec()
    argument_spec.update(
        dict(
            object=dict(
                type="str",
                required=True,
                choices=["role", "admin_attach", "ds_attach"],
            ),
            state=dict(type="str", default="present", choices=["absent", "present"]),
            name=dict(type="str"),
            description=dict(type="str"),
            permissions=dict(
                type="list",
                elements="dict",
                options=dict(
                    resource=dict(type="str", required=True),
                    actions=dict(type="list", elements="str", required=True),
                ),
            ),
            admin=dict(type="str"),
            ds_role=dict(type="str"),
            policies=dict(type="list", elements="str"),
            context=dict(type="str", default=""),
        )
    )

    required_if = [
        ("object", "role", ["name"]),
        ("object", "admin_attach", ["admin", "policies"]),
        ("object", "ds_attach", ["ds_role", "policies"]),
    ]

    module = AnsibleModule(
        argument_spec, required_if=required_if, supports_check_mode=True
    )

    if not HAS_PYPURECLIENT:
        module.fail_json(msg="py-pure-client sdk is required for this module")

    _end_removal_of_no_name(module)
    _refuse_pattern_to_attach(module)
    blade = get_system(module)
    api_version = get_rest_api_version(blade)
    ctx_kwargs = _ctx(module, api_version)

    obj = module.params["object"]
    if obj == "role":
        _handle_role(module, blade, api_version, ctx_kwargs)
    elif obj == "admin_attach":
        _handle_attach(module, blade, api_version, ctx_kwargs, "admin")
    else:
        _handle_attach(module, blade, api_version, ctx_kwargs, "ds_role")


if __name__ == "__main__":
    main()
