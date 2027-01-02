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
module: purefb_mgmt_auth_policy
version_added: '1.28.0'
short_description: Manage FlashBlade Management Authentication Policies and their members
description:
- Create, update, or delete a FlashBlade Management Authentication Policy.
- Management authentication policies define which authentication factors
  (password, SSH key/certificate/FIDO2 key) admins must or may present.
  Currently the SSH interface is supported.
- Reconcile the declarative list of members (admins and/or the array) the
  policy is attached to.
- A member can be attached to at most one management authentication policy
  at a time; the array does not move members between policies implicitly.
- Management authentication policies are array-level objects and cannot be
  placed in a realm. An administrator whose access is limited to a realm
  may not read or change them; run this module as an administrator with
  array-wide access.
author:
- Everpure Ansible Team (@avk) <pure-ansible-team@everpuredata.com>
notes:
- Changing an attached policy affects subsequent SSH logins for its members
  (existing sessions are unaffected). Misconfiguration can lock
  administrators out of SSH access - review changes with check mode first.
- The built-in C(default-authentication-policy) is not protected by the
  array; it can be modified or deleted like any other policy and is the
  fallback for members without an explicit policy. Change it with care.
- Moving a member between policies (I(replace_existing=true)) is not
  atomic on the array; the member is briefly unattached during the move,
  and if the move fails midway it is left without a policy until the
  task is re-run.
- Deletion safety is enforced by this module, not by the array - the
  array will delete a policy that still has members attached, silently
  detaching them.
- When I(state=absent), configuration and membership options are ignored.
options:
  name:
    description:
    - Name of the management authentication policy.
    - The array refuses a realm-qualified name (C(realm::name)).
    - No policy has a name that is empty or holds a comma or C(*), which the
      array reads as a list of names and as a pattern. With I(state=absent)
      such a name reports no change, with a warning, and nothing is removed. A
      task that removes reads one name with a comma before or after it, such as
      C(name,), as that name, as the array does.
    - A task manages one policy. With I(state=present) a name that holds a
      comma or C(*) is refused.
    type: str
    required: true
  state:
    description:
    - Whether the policy should exist.
    - I(state=absent) reports no change for a policy that does not exist,
      also on an array that has no management authentication policies.
    default: present
    choices: [ absent, present ]
    type: str
  enabled:
    description:
    - Whether the policy is active. Members of a disabled policy fall back
      to the platform default authentication behavior.
    - Omit to leave unchanged on an existing policy; defaults to C(true)
      when creating a new policy.
    type: bool
  ssh_allowed_methods:
    description:
    - Authentication methods where any one method is sufficient for SSH
      login.
    - Mutually exclusive with I(ssh_required_methods) - a policy uses one
      mode or the other. Supplying this list switches the policy to allowed
      mode and clears any required methods.
    - C(default) permits whatever methods the FlashBlade supports for the
      interface and version.
    - Omit to leave the current SSH configuration unchanged.
    type: list
    elements: str
    choices: [ password, key, default ]
  ssh_required_methods:
    description:
    - Authentication methods that must all be presented for SSH login.
    - Mutually exclusive with I(ssh_allowed_methods) - a policy uses one
      mode or the other. Supplying this list switches the policy to required
      mode and clears any allowed methods.
    - C(default) is not valid as a required method.
    - Omit to leave the current SSH configuration unchanged.
    type: list
    elements: str
    choices: [ password, key ]
  members:
    description:
    - Declarative list of members the policy is attached to.
    - Setting the list will attach missing members and detach any member
      not listed here.
    - Omit (or set to C(null)) to leave current membership untouched.
    - Provide an empty list to detach every member from the policy.
    - Attaching a member that is attached to a different policy fails
      unless I(replace_existing=true).
    - The members are checked before anything is written. A task that fails
      on a member that does not exist, on a service account or on a member
      of a different policy changes neither the policy nor its members.
    type: list
    elements: dict
    suboptions:
      name:
        description:
        - Name of the member (a local admin name, or the FlashBlade array
          name for I(type=array)).
        - An admin is named without a realm prefix, whatever the scope of
          its management access policies. Admins are array-level objects,
          so a realm-qualified name (C(realm::name)) matches no admin.
        - A service account cannot be a member. The array attaches no
          management authentication policy to it, so the task fails, in
          check mode too.
        - Member names are compared without regard to letter case and to
          blanks around them, as the array does, so a member written in
          another letter case than the array stores is the same member.
        - This is the name of one member. A name that holds a comma or
          C(*), which the array reads as a list of names and as a pattern,
          is refused.
        type: str
        required: true
      type:
        description:
        - Type of the member.
        type: str
        required: true
        choices: [ admin, array ]
  replace_existing:
    description:
    - Whether a member currently attached to a different management
      authentication policy may be detached from it and attached to this
      policy (detach-then-attach).
    - When C(false) a conflicting assignment fails the task, naming the
      conflicting policy.
    type: bool
    default: false
  context:
    description:
    - Name of fleet member on which to perform the operation.
    - This requires the array receiving the request is a member of a fleet
      and the context name to be a member of the same fleet.
    type: str
    default: ""
extends_documentation_fragment:
- everpure.flashblade.everpure.fb
"""

EXAMPLES = r"""
- name: Create a policy allowing password or key
  everpure.flashblade.purefb_mgmt_auth_policy:
    name: ssh-flexible
    ssh_allowed_methods:
      - password
      - key
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Create an MFA policy (password AND key) attached to two admins
  everpure.flashblade.purefb_mgmt_auth_policy:
    name: ssh-mfa
    ssh_required_methods:
      - password
      - key
    members:
      - name: alice
        type: admin
      - name: bob
        type: admin
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Switch an existing policy from required to allowed mode
  everpure.flashblade.purefb_mgmt_auth_policy:
    name: ssh-mfa
    ssh_allowed_methods:
      - key
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Attach the array baseline, moving it from its current policy
  everpure.flashblade.purefb_mgmt_auth_policy:
    name: ssh-mfa
    members:
      - name: my-flashblade
        type: array
    replace_existing: true
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Detach every member from a policy
  everpure.flashblade.purefb_mgmt_auth_policy:
    name: ssh-mfa
    members: []
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Delete a policy (fails while members are attached)
  everpure.flashblade.purefb_mgmt_auth_policy:
    name: ssh-mfa
    state: absent
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641
"""

RETURN = r"""
"""

HAS_PYPURECLIENT = True
try:
    from pypureclient.flashblade import (
        ManagementAuthenticationPolicy,
        ManagementAuthenticationPolicyConfig,
        ManagementAuthenticationPolicyPost,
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
    get_error_message,
    get_rest_api_version,
    same_object_name,
)
from ansible_collections.everpure.flashblade.plugins.module_utils.version import (
    LooseVersion,
)

MIN_MGMT_AUTH_API_VERSION = "2.22"
CONTEXT_API_VERSION = "2.17"
# Product design exempts these users from authentication-policy membership;
# the module must never attach or detach them.
PROTECTED_ADMINS = frozenset(["ir", "pureeng"])
# admin_type of an account that is REST-only. The array refuses to attach a
# management authentication policy to it.
SERVICE_ACCOUNT = "service-account"
# Module member type -> REST member_types value.
MEMBER_TYPE_API = {"admin": "admins", "array": "arrays"}
MEMBER_TYPE_MODULE = {"admins": "admin", "arrays": "array"}


def _ctx(module, api_version):
    """Return the context_names kwargs dict when the array supports it."""
    if not module.params.get("context"):
        return {}
    if LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version):
        return {"context_names": [module.params["context"]]}
    return {}


def _validate_methods(module):
    """Reject invalid SSH method lists before any API call.

    The argument spec enforces per-list choices ('default' is only a choice
    of ssh_allowed_methods) and mutual exclusion; this adds the rules the
    spec cannot express.
    """
    for param in ("ssh_allowed_methods", "ssh_required_methods"):
        methods = module.params[param]
        if methods is None:
            continue
        if not methods:
            module.fail_json(
                msg=(
                    "{0} must contain at least one method. To switch modes "
                    "supply the new mode's non-empty list; the other mode is "
                    "cleared automatically."
                ).format(param)
            )
        if len(set(methods)) != len(methods):
            module.fail_json(msg="Duplicate method in {0}".format(param))


def _member_key(member_type, member_name):
    """Key a member is compared by.

    The array matches member names without regard to letter case and to
    blanks around them and returns the stored spelling, so the spelling of
    the task is no drift.
    """
    return (member_type, member_name.strip().lower())


def _check_one_name(module):
    """Fail when ``name`` is not the name of one policy.

    The array reads a comma as the separator of a list of names and * as a
    wildcard, and answers a read with every policy that matches. The first
    of them would be taken for the policy of the task, the members of all
    of them for its members, and the name would go on to the requests that
    change the policy and detach members. Neither character can be part of
    a policy name, so the name is refused before the array is asked.
    """
    name = module.params["name"]
    if "," in name or "*" in name:
        module.fail_json(
            msg=(
                "Policy name {0} is not the name of one policy: the array "
                "reads a comma as the separator of a list of names and * as "
                "a wildcard. A task manages one policy."
            ).format(name)
        )


def _validate_members(module):
    members = module.params["members"]
    if not members:
        return
    seen = {}
    arrays = 0
    for member in members:
        if "," in member["name"] or "*" in member["name"]:
            # The array would answer the lookups of such a member with every
            # admin of the list or pattern, and the attach would name them.
            module.fail_json(
                msg=(
                    "Member name {0} is not the name of one {1}: the array "
                    "reads a comma as the separator of a list of names and * "
                    "as a wildcard."
                ).format(member["name"], member["type"])
            )
        key = _member_key(member["type"], member["name"])
        if seen.get(key) == member["name"]:
            module.fail_json(
                msg="Duplicate member (name={0}, type={1}) in members".format(
                    member["name"], member["type"]
                )
            )
        if key in seen:
            module.fail_json(
                msg=(
                    "Duplicate member in members: {0} and {1} are the same "
                    "{2}. Member names are compared without regard to "
                    "letter case and to blanks around them."
                ).format(seen[key], member["name"], member["type"])
            )
        seen[key] = member["name"]
        if member["type"] == "array":
            arrays += 1
        elif member["name"].strip().lower() in PROTECTED_ADMINS:
            # The array ignores blanks around a name, so they are no way
            # around this check.
            module.fail_json(
                msg=(
                    "Admin {0} is exempt from management authentication "
                    "policies and cannot be attached."
                ).format(member["name"])
            )
    if arrays > 1:
        module.fail_json(msg="members may contain at most one array member")


def _get_policy(module, blade, ctx_kwargs):
    """The policy object, or None when it does not exist.

    A missing policy is itself a 400 here ("Management authentication
    policy does not exist."), so only that error reads as None - any
    other failure fails the task rather than masquerading as "absent"
    (which would let state=absent report ok on a transient error). A
    context that names no array of the fleet is reported as such.
    """
    res = blade.get_management_authentication_policies(
        names=[module.params["name"]], **ctx_kwargs
    )
    if res.status_code == 200:
        items = list(res.items)
        return items[0] if items else None
    error = get_error_message(res)
    if error and "policy does not exist" in str(error).lower():
        return None
    module.fail_json(
        msg=context_not_in_fleet(res, module.params.get("context"))
        or "Failed to read policy {0}. Error: {1}".format(module.params["name"], error)
    )


def _get_members(module, blade, ctx_kwargs, name=None):
    """Current membership as a set of (module_type, member_name).

    ``name`` is the policy as the array stores it, when the caller has read
    it. The members are read under the name of the task otherwise.
    """
    res = blade.get_management_authentication_policies_members(
        policy_names=[name or module.params["name"]], **ctx_kwargs
    )
    if res.status_code != 200:
        module.fail_json(
            msg="Failed to list members of policy {0}. Error: {1}".format(
                module.params["name"], get_error_message(res)
            )
        )
    return set(
        (MEMBER_TYPE_MODULE[item.member.resource_type], item.member.name)
        for item in res.items
    )


def _get_member_current_policy(module, blade, member_type, member_name, ctx_kwargs):
    """Where the member is attached, or None.

    Returns (policy name, member name), both as the array stores them.
    A failed lookup fails the task - treating it as "no conflict" would
    silently skip the preflight this call exists for.
    """
    res = blade.get_management_authentication_policies_members(
        member_names=[member_name],
        member_types=[MEMBER_TYPE_API[member_type]],
        **ctx_kwargs,
    )
    if res.status_code != 200:
        module.fail_json(
            msg=("Failed to look up current policy for {0} {1}. Error: {2}").format(
                member_type, member_name, get_error_message(res)
            )
        )
    items = list(res.items)
    if not items:
        return None
    return (items[0].policy.name, items[0].member.name)


def _desired_ssh_config(module):
    """Desired (mode, methods-set) from the params, or None when omitted."""
    if module.params["ssh_allowed_methods"] is not None:
        return ("allowed", set(module.params["ssh_allowed_methods"]))
    if module.params["ssh_required_methods"] is not None:
        return ("required", set(module.params["ssh_required_methods"]))
    return None


def _current_ssh_config(existing):
    """Current (mode, methods-set) of a policy.

    The array reports the inactive mode as an empty list, so exactly one
    mode is non-empty on a configured policy.
    """
    allowed = set(getattr(existing.ssh, "allowed_methods", None) or [])
    required = set(getattr(existing.ssh, "required_methods", None) or [])
    if required:
        return ("required", required)
    return ("allowed", allowed)


def _build_ssh_config(mode, methods):
    """SSH config body with the opposite mode explicitly cleared.

    PATCH replaces the ssh object wholesale (verified on REST 2.28: an
    omitted list is cleared too), but the explicit empty list keeps the
    request self-describing and version-safe.
    """
    if mode == "allowed":
        return ManagementAuthenticationPolicyConfig(
            allowed_methods=sorted(methods), required_methods=[]
        )
    return ManagementAuthenticationPolicyConfig(
        allowed_methods=[], required_methods=sorted(methods)
    )


def _warn_if_live(module, blade, ctx_kwargs):
    """Warn when changing authentication requirements on an attached policy."""
    if _get_members(module, blade, ctx_kwargs):
        module.warn(
            "Policy {0} is attached to one or more members. The new "
            "authentication requirements apply to their subsequent SSH "
            "logins.".format(module.params["name"])
        )


def _validate_members_exist(module, blade, members, ctx_kwargs):
    """Fail when a desired member does not exist or cannot be a member.

    The members relationship GET returns 200 with no items for a
    nonexistent member - indistinguishable from "no policy attached" - so
    existence has to come from the admins/arrays endpoints. Runs in check
    mode too, so check mode catches a mistyped member name.

    The same read tells a service account from a user. The array attaches
    no management authentication policy to a service account, so such a
    member is refused here, before a policy is created or a member is
    attached or detached.
    """
    for member_type, member_name in sorted(members):
        if member_type == "admin":
            res = blade.get_admins(names=[member_name], **ctx_kwargs)
            if res.status_code != 200:
                # A missing admin is a 400 "Admin does not exist." here;
                # passing the array's error through keeps a transient
                # failure from masquerading as a missing member.
                module.fail_json(
                    msg=(
                        "Member admin {0} does not exist or could not be "
                        "verified. Error: {1}"
                    ).format(member_name, get_error_message(res))
                )
            for admin in res.items:
                if getattr(admin, "admin_type", None) == SERVICE_ACCOUNT:
                    module.fail_json(
                        msg=(
                            "Admin {0} is a service account. A management "
                            "authentication policy cannot be attached to a "
                            "service account."
                        ).format(member_name)
                    )
        else:
            res = blade.get_arrays(**ctx_kwargs)
            if res.status_code != 200:
                module.fail_json(
                    msg=(
                        "Member array {0} could not be verified. " "Error: {1}"
                    ).format(member_name, get_error_message(res))
                )
            if not any(
                array.name.lower() == member_name.lower() for array in res.items
            ):
                module.fail_json(
                    msg="Member array {0} does not exist.".format(member_name)
                )


def _find_member_conflicts(module, blade, members, ctx_kwargs):
    """Read-only lookup of members attached to a different policy.

    Returns a list of (member_type, member_name, other_policy_name,
    stored_member_name): the member as the task names it and as the array
    stores it on the other policy.
    """
    conflicts = []
    for member_type, member_name in sorted(members):
        attachment = _get_member_current_policy(
            module, blade, member_type, member_name, ctx_kwargs
        )
        # The policy of the task is found by the array without regard to
        # letter case and to blanks around the name, so it is compared so.
        if attachment and not same_object_name(attachment[0], module.params["name"]):
            conflicts.append((member_type, member_name) + attachment)
    return conflicts


def _fail_on_member_conflicts(module, conflicts):
    if conflicts and not module.params["replace_existing"]:
        module.fail_json(
            msg=(
                "Cannot attach members already attached to another "
                "management authentication policy: {0}. Set "
                "replace_existing=true to move them."
            ).format(
                ", ".join(
                    "{0} {1} (attached to {2})".format(*conflict[:3])
                    for conflict in conflicts
                )
            )
        )


def _plan_members(module, blade, ctx_kwargs):
    """Diff desired members against actual and check the members to attach.

    Reads only. Returns None when I(members) is omitted, otherwise
    (to_add, to_remove, conflicts). A member that cannot be attached fails
    the task here, so the caller can plan the members before it writes
    anything.
    """
    desired_list = module.params["members"]
    if desired_list is None:
        return None

    # Compared by _member_key: a member is attached under the spelling of
    # the task and detached under the spelling the array stores.
    desired = dict(
        (_member_key(member["type"], member["name"]), (member["type"], member["name"]))
        for member in desired_list
    )
    current = dict(
        (_member_key(*member), member)
        for member in _get_members(module, blade, ctx_kwargs)
    )

    to_add = set(member for key, member in desired.items() if key not in current)
    to_remove = set(
        member
        for key, member in current.items()
        if key not in desired
        # Never detach exempt users, even if the array reports them.
        and not (member[0] == "admin" and member[1].lower() in PROTECTED_ADMINS)
    )

    # Existence and conflict checks run in check mode too so that check
    # mode fails exactly where a real run would.
    _validate_members_exist(module, blade, to_add, ctx_kwargs)
    conflicts = _find_member_conflicts(module, blade, to_add, ctx_kwargs)
    _fail_on_member_conflicts(module, conflicts)
    return (to_add, to_remove, conflicts)


def _apply_members(module, blade, ctx_kwargs, plan):
    """Detach and attach the members of a plan of _plan_members.

    Returns True if any change was made (or would be made in check-mode).
    """
    if plan is None:
        return False
    to_add, to_remove, conflicts = plan

    if not to_add and not to_remove:
        return False

    if module.check_mode:
        return True

    for member_type, member_name in sorted(to_remove):
        res = blade.delete_management_authentication_policies_members(
            policy_names=[module.params["name"]],
            member_names=[member_name],
            member_types=[MEMBER_TYPE_API[member_type]],
            **ctx_kwargs,
        )
        if res.status_code != 200:
            module.fail_json(
                msg=("Failed to detach {0} {1} from policy {2}. Error: {3}").format(
                    member_type,
                    member_name,
                    module.params["name"],
                    get_error_message(res),
                )
            )

    # Attach each member as a tight detach->attach pair. The array offers
    # no atomic move (member-side POSTs refuse an attached member just
    # like the policy-side one), so a moved member is unavoidably
    # unattached between its own two calls - but only between those two,
    # and a failure orphans at most that one member. The detach names the
    # member as the array stores it, the attach as the task writes it.
    conflict_by_member = dict((conflict[:2], conflict[2:]) for conflict in conflicts)
    for member_type, member_name in sorted(to_add):
        other, stored_name = conflict_by_member.get(
            (member_type, member_name), (None, None)
        )
        if other:
            res = blade.delete_management_authentication_policies_members(
                policy_names=[other],
                member_names=[stored_name],
                member_types=[MEMBER_TYPE_API[member_type]],
                **ctx_kwargs,
            )
            if res.status_code != 200:
                module.fail_json(
                    msg=("Failed to detach {0} {1} from policy {2}. Error: {3}").format(
                        member_type, member_name, other, get_error_message(res)
                    )
                )
        res = blade.post_management_authentication_policies_members(
            policy_names=[module.params["name"]],
            member_names=[member_name],
            member_types=[MEMBER_TYPE_API[member_type]],
            **ctx_kwargs,
        )
        if res.status_code != 200:
            orphan_note = ""
            if other:
                orphan_note = (
                    " {0} {1} is currently attached to no policy; re-run "
                    "the task to attach it."
                ).format(member_type, member_name)
            module.fail_json(
                msg=("Failed to attach {0} {1} to policy {2}. Error: {3}{4}").format(
                    member_type,
                    member_name,
                    module.params["name"],
                    get_error_message(res),
                    orphan_note,
                )
            )

    return True


def reconcile_members(module, blade, ctx_kwargs):
    """Diff desired members against actual; attach/detach to converge.

    Returns True if any change was made (or would be made in check-mode).
    """
    return _apply_members(
        module, blade, ctx_kwargs, _plan_members(module, blade, ctx_kwargs)
    )


def _stored_name(module, existing):
    """The name of the policy as the array returned it, for a removal.

    The array finds a policy without regard to letter case and to blanks
    around the name, so the name of the task can differ from the stored one.
    """
    stored = getattr(existing, "name", None)
    if isinstance(stored, str) and stored:
        return stored
    return module.params["name"]


def delete_policy(module, blade, ctx_kwargs, existing):
    """Guarded delete of ``existing``, the policy the array returned.

    The array allows deleting an attached policy, so the members check
    must live client-side. The members are read and the policy is deleted
    under the name the array stores.
    """
    stored = _stored_name(module, existing)
    if _get_members(module, blade, ctx_kwargs, stored):
        module.fail_json(
            msg=(
                "Authentication policy {0} has attached members. Detach "
                "members first (members: [] with state: present)."
            ).format(module.params["name"])
        )
    if not module.check_mode:
        res = blade.delete_management_authentication_policies(
            names=[stored], **ctx_kwargs
        )
        if res.status_code != 200:
            module.fail_json(
                msg="Failed to delete policy {0}. Error: {1}".format(
                    module.params["name"], get_error_message(res)
                )
            )
    module.exit_json(changed=True)


def create_policy(module, blade, ctx_kwargs):
    desired_ssh = _desired_ssh_config(module)
    if desired_ssh is None:
        module.fail_json(
            msg=(
                "Creating a policy requires ssh_allowed_methods or "
                "ssh_required_methods."
            )
        )
    enabled = module.params["enabled"]
    if enabled is None:
        enabled = True

    # Preflight member existence and conflicts before the policy POST so
    # a refused attach cannot leave a half-created policy behind, and so
    # check mode fails exactly where a real run would.
    if module.params["members"]:
        desired_members = set(
            (member["type"], member["name"]) for member in module.params["members"]
        )
        _validate_members_exist(module, blade, desired_members, ctx_kwargs)
        _fail_on_member_conflicts(
            module,
            _find_member_conflicts(module, blade, desired_members, ctx_kwargs),
        )

    if module.check_mode:
        module.exit_json(changed=True)

    res = blade.post_management_authentication_policies(
        names=[module.params["name"]],
        policy=ManagementAuthenticationPolicyPost(
            enabled=enabled,
            ssh=_build_ssh_config(*desired_ssh),
        ),
        **ctx_kwargs,
    )
    if res.status_code != 200:
        module.fail_json(
            msg="Failed to create policy {0}. Error: {1}".format(
                module.params["name"], get_error_message(res)
            )
        )
    reconcile_members(module, blade, ctx_kwargs)
    module.exit_json(changed=True)


def update_policy(module, blade, ctx_kwargs, existing):
    changed = False

    # The members are read and checked before the policy is patched, so a
    # task that is refused on its members leaves the policy as it was.
    member_plan = _plan_members(module, blade, ctx_kwargs)

    patch_kwargs = {}
    if (
        module.params["enabled"] is not None
        and module.params["enabled"] != existing.enabled
    ):
        patch_kwargs["enabled"] = module.params["enabled"]

    desired_ssh = _desired_ssh_config(module)
    if desired_ssh is not None and desired_ssh != _current_ssh_config(existing):
        patch_kwargs["ssh"] = _build_ssh_config(*desired_ssh)

    if patch_kwargs:
        changed = True
        _warn_if_live(module, blade, ctx_kwargs)
        if not module.check_mode:
            res = blade.patch_management_authentication_policies(
                names=[module.params["name"]],
                policy=ManagementAuthenticationPolicy(**patch_kwargs),
                **ctx_kwargs,
            )
            if res.status_code != 200:
                module.fail_json(
                    msg="Failed to update policy {0}. Error: {1}".format(
                        module.params["name"], get_error_message(res)
                    )
                )

    if _apply_members(module, blade, ctx_kwargs, member_plan):
        changed = True

    module.exit_json(changed=changed)


def main():
    argument_spec = purefb_argument_spec()
    argument_spec.update(
        dict(
            name=dict(type="str", required=True),
            state=dict(type="str", default="present", choices=["absent", "present"]),
            enabled=dict(type="bool"),
            ssh_allowed_methods=dict(
                type="list",
                elements="str",
                choices=["password", "key", "default"],
            ),
            ssh_required_methods=dict(
                type="list",
                elements="str",
                choices=["password", "key"],
            ),
            members=dict(
                type="list",
                elements="dict",
                options=dict(
                    name=dict(type="str", required=True),
                    type=dict(
                        type="str",
                        required=True,
                        choices=["admin", "array"],
                    ),
                ),
            ),
            replace_existing=dict(type="bool", default=False),
            context=dict(type="str", default=""),
        )
    )

    module = AnsibleModule(
        argument_spec,
        mutually_exclusive=[["ssh_allowed_methods", "ssh_required_methods"]],
        supports_check_mode=True,
    )

    if not HAS_PYPURECLIENT:
        module.fail_json(msg="py-pure-client sdk is required for this module")

    state = module.params["state"]
    # No policy has a name that is empty or holds a comma or *, which the
    # array reads as a list of names and as a pattern. For state=absent such
    # a policy is absent, which is settled before the array is contacted. A
    # task that creates or changes is refused.
    absent_unless_one_object_name(module, ["name"])
    if state == "present":
        _check_one_name(module)
        _validate_methods(module)
        _validate_members(module)

    blade = get_system(module)
    api_version = get_rest_api_version(blade)
    if LooseVersion(MIN_MGMT_AUTH_API_VERSION) > LooseVersion(api_version):
        if state == "absent" and not module.params.get("context"):
            # An array without management authentication policies holds
            # none to remove. With a context the policy would be on another
            # array, which cannot be asked through this one.
            module.exit_json(changed=False)
        module.fail_json(
            msg=(
                "FlashBlade REST version {0} does not support management "
                "authentication policies (requires {1}+)."
            ).format(api_version, MIN_MGMT_AUTH_API_VERSION)
        )
    ctx_kwargs = _ctx(module, api_version)

    existing = _get_policy(module, blade, ctx_kwargs)

    if state == "absent":
        if existing is None:
            module.exit_json(changed=False)
        delete_policy(module, blade, ctx_kwargs, existing)
    else:
        if existing is None:
            create_policy(module, blade, ctx_kwargs)
        else:
            update_policy(module, blade, ctx_kwargs, existing)


if __name__ == "__main__":
    main()
