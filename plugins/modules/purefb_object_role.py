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
module: purefb_object_role
version_added: '1.30.0'
short_description: Manage FlashBlade Object Store Roles
description:
- Create, update or delete FlashBlade object store roles and attach or
  detach object store access policies to them.
- Object store roles are part of Object Identity Federation. An identity
  from a trusted identity provider assumes a role through STS and acts with
  the permissions of the access policies attached to the role.
- Requires FlashBlade REST API 2.17 (Purity//FB 4.5.6) or higher.
- Roles cannot be renamed. Only the maximum session duration and the
  attached access policies can be changed after creation.
- Trust policy rules, which define who may assume the role, are not managed
  by this module.
author:
- Everpure Ansible Team (@sdodsley) <pure-ansible-team@everpuredata.com>
options:
  name:
    description:
    - Name of the role within the object store account.
    - Give only the role name. A role lives in the realm of its account, so
      a realm prefix goes on I(account). A name that contains C(::) or C(/)
      is rejected.
    - A task names one role. A I(name) or an I(account) with a C(*), which
      the array reads as a pattern, is refused.
    - With I(state=absent) a name that no role can have reports no change
      with a warning, and nothing is deleted. That is a I(name) or an
      I(account) that is empty or holds a comma or C(*), and a I(name) that
      contains C(::) or C(/). A task that removes reads one name with a comma
      before or after it, such as C(name,), as that name, as the array does.
    type: str
    required: true
  account:
    description:
    - Name of the object store account that owns the role.
    - For an account that lives in a realm use the realm-qualified name
      C(realm::account).
    - The account must already exist (see M(everpure.flashblade.purefb_s3acc)).
    type: str
    required: true
  state:
    description:
    - Whether the role should exist.
    - With I(state=absent) a role, an account or a realm that does not exist
      reports no change, and I(max_session_duration) and the policy options
      are not looked at.
    default: present
    choices: [ absent, present ]
    type: str
  max_session_duration:
    description:
    - Maximum duration of a session that assumes the role.
    - Either a number of milliseconds or a number with a unit, for example
      C(1h), C(90m) or C(3600s).
    - Must be between C(1h) and C(12h). A new role defaults to C(1h).
    - When omitted on an existing role the current value is left unchanged.
    type: str
  access_policies:
    description:
    - Object store access policies to attach to the role.
    - Use the built-in C(pure:policy/...) names or policies of the role's
      account in the form C(account/policy), or C(realm::account/policy)
      when the account lives in a realm. A bare policy name is qualified
      with I(account), including its realm prefix.
    - A role can only use the built-in policies and the policies of its own
      account. A policy of any other account is rejected before anything is
      changed.
    - Policies already attached are left in place. Other policies attached
      to the role are only detached when listed in I(remove_access_policies)
      or when I(exclusive=true).
    - Every listed policy must exist. A policy is identified by the name the
      array returns for it, so a name given in another case than the array
      stores refers to the same policy.
    - Each entry names one policy. An entry with a C(*) or a comma, which
      the array reads as a pattern or as a list of names, is refused.
    type: list
    elements: str
  remove_access_policies:
    description:
    - Object store access policies to detach from the role.
    - Uses the same naming as I(access_policies).
    - A policy that is not attached to the role is left alone. That holds
      for a policy that does not exist and for a policy of another account
      too, as neither can be attached to the role.
    - An entry that no policy can have as its name, which is one that is
      empty or holds a comma or C(*), is left out with a warning. An entry that
      is one name with a comma before or after it, such as C(name,), is that
      name.
    type: list
    elements: str
  exclusive:
    description:
    - When C(true), every policy attached to the role that is not listed in
      I(access_policies) is detached.
    - Setting C(true) without I(access_policies) detaches every policy from
      the role.
    type: bool
    default: false
  context:
    description:
    - Name of fleet member on which to perform the operation.
    - This requires the array receiving the request is a member of a fleet
      and the context name to be a member of the same fleet.
    type: str
    default: ""
notes:
- The Everpure Quick Start Guide "Object Identity Federation on FlashBlade"
  describes how identity providers, roles and trust policies fit together.
extends_documentation_fragment:
- everpure.flashblade.everpure.fb
"""

EXAMPLES = r"""
- name: Create a role with the default one hour session duration
  everpure.flashblade.purefb_object_role:
    account: acme
    name: backup-writer
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Create a role with a four hour session limit and two policies
  everpure.flashblade.purefb_object_role:
    account: acme
    name: analytics
    max_session_duration: 4h
    access_policies:
      - pure:policy/object-read
      - pure:policy/object-list
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Attach an account-scoped policy, keeping the policies already attached
  everpure.flashblade.purefb_object_role:
    account: acme
    name: analytics
    access_policies:
      - acme/reports-only
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Create a role in an account that lives in a realm
  everpure.flashblade.purefb_object_role:
    account: realm1::acme
    name: analytics
    access_policies:
      - pure:policy/object-list
      - realm1::acme/reports-only
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Detach a policy from a role
  everpure.flashblade.purefb_object_role:
    account: acme
    name: analytics
    remove_access_policies:
      - pure:policy/object-list
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Make the attached policy set exactly object-read
  everpure.flashblade.purefb_object_role:
    account: acme
    name: analytics
    access_policies:
      - pure:policy/object-read
    exclusive: true
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Delete a role
  everpure.flashblade.purefb_object_role:
    account: acme
    name: analytics
    state: absent
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641
"""

RETURN = r"""
role:
  description: The role after the operation.
  returned: success, when I(state=present)
  type: dict
  contains:
    name:
      description:
      - Full name of the role in the form C(account/role), or
        C(realm::account/role) when the account lives in a realm.
      type: str
      sample: acme/analytics
    account:
      description:
      - Name of the owning object store account, in the form
        C(realm::account) when it lives in a realm.
      type: str
      sample: acme
    prn:
      description: Pure Resource Name of the role.
      type: str
      sample: "prn::iam:array-id/local:obj-account-id/42:role/analytics"
    max_session_duration:
      description: Maximum session duration in milliseconds.
      type: int
      sample: 14400000
    trusted_entities:
      description: Names of the entities trusted by the role.
      type: list
      elements: str
      sample: []
    access_policies:
      description:
      - Names of the access policies attached to the role. A policy of an
        account that lives in a realm is named C(realm::account/policy).
      type: list
      elements: str
      sample: ["pure:policy/object-read", "pure:policy/object-list"]
"""


HAS_PYPURECLIENT = True
try:
    from pypureclient.flashblade import (
        ObjectStoreRole,
        ObjectStoreRolePost,
    )
except ImportError:
    HAS_PYPURECLIENT = False

import re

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
    local_array_name,
    one_object_name,
    removed_object_name,
    use_removed_object_name,
)
from ansible_collections.everpure.flashblade.plugins.module_utils.version import (
    LooseVersion,
)

MIN_REQUIRED_API_VERSION = "2.17"
MIN_SESSION_MS = 3600000
MAX_SESSION_MS = 43200000
UNIT_MS = {"h": 3600000, "m": 60000, "s": 1000}
DURATION_RE = re.compile(r"^(\d+)\s*([hms])$", re.IGNORECASE)
# Why an entry with a comma or a * is no name, as the name check of the
# collection words it
LIST_OR_PATTERN = "the array reads a comma as a separator of names and * as a pattern"
ONE_NAME = {
    "account": "account must be the name of one object store account",
    "name": "name must be the name of one role",
    "access_policies": "Each entry of access_policies must be the name of one "
    "access policy",
}


def _context_kwargs(module):
    """Return context_names kwargs when a context is set.

    Roles require REST 2.17, the same version that introduced fleet
    contexts, so context_names is always accepted once the gate passed.
    """
    if module.params["context"]:
        return {"context_names": [module.params["context"]]}
    return {}


def _duration_to_ms(module, value):
    """Convert a duration ('2h', '90m', '3600s' or milliseconds) to ms."""
    text = str(value).strip()
    if text.isdigit():
        millis = int(text)
    else:
        match = DURATION_RE.match(text)
        if not match:
            module.fail_json(
                msg=(
                    "Invalid max_session_duration '{0}'. Use milliseconds or a "
                    "value such as 1h, 90m or 3600s."
                ).format(value)
            )
        millis = int(match.group(1)) * UNIT_MS[match.group(2).lower()]
    if millis < MIN_SESSION_MS or millis > MAX_SESSION_MS:
        module.fail_json(
            msg=(
                "max_session_duration must be between 1h and 12h "
                "(3600000 to 43200000 milliseconds), got '{0}'."
            ).format(value)
        )
    return millis


def _dedupe(items):
    seen = []
    for item in items:
        if item not in seen:
            seen.append(item)
    return seen


def _full_role_name(module):
    return module.params["account"] + "/" + module.params["name"]


def _check_role_name(module):
    """Fail when the role name carries a realm prefix or an account name.

    A role is placed by its account: account/role, or realm::account/role
    for an account in a realm. The array accepts neither separator in a
    role name, and its answer to a realm prefix on the role of an account
    outside a realm is the misleading "Realm does not exist."
    """
    name = module.params["name"]
    if "::" in name or "/" in name:
        if module.params["state"] == "absent":
            # no role has such a name, so there is none to delete
            module.warn(
                "name {0!r} is not the name of one role: a role name cannot "
                "contain '::' or '/'. Nothing was removed.".format(name)
            )
            module.exit_json(changed=False)
        module.fail_json(
            msg=(
                "Invalid role name '{0}': a role name cannot contain '::' or "
                "'/'. Give only the role name in name and put the realm "
                "prefix on account (realm::account)."
            ).format(name)
        )


def _check_one_names(module):
    """Fail a task that creates or changes for a name that the array reads
    as more than one.

    In a read the array takes * in a name as a pattern and answers with
    every object that matches. The first of them would be taken for the
    account, the role or the policy of the task: a role the task does not
    name would be changed, or a policy it does not name attached. No
    account, role or policy has a * in its name.

    A comma in an entry of access_policies is read as a separator of names:
    the first policy of the answer would be attached and, with exclusive,
    the others detached. A comma in name is left to the array, which
    allows one in the name of a role.

    All of this is refused before anything is read. A task with
    state=absent is settled before this is called.
    """
    for option in ("account", "name"):
        value = module.params[option]
        if value and "*" in value:
            module.fail_json(
                msg="{0}: in {1} the array reads * as a pattern.".format(
                    ONE_NAME[option], value
                )
            )
    for value in module.params["access_policies"] or []:
        if value and ("*" in value or "," in value):
            module.fail_json(
                msg="{0}: in {1} the array reads * as a pattern and a comma as "
                "a separator of names.".format(ONE_NAME["access_policies"], value)
            )


def _name_parts(module):
    """Return the parts of the name of the role of the task, each under the
    label a warning gives it.

    The array names a role account/role and an account in a realm
    realm::account. Each part has to be a name: an empty part is hidden by
    the others when the whole name is looked at.
    """
    parts = {"name": module.params["name"]}
    realm, separator, account = module.params["account"].rpartition("::")
    if separator:
        parts["realm in account"] = realm
    parts["account"] = account
    return parts


def _one_policy_name(policy):
    """Return an entry as the name of one access policy, and why it is none.

    A policy is named pure:policy/name, account/policy or
    realm::account/policy, and a bare name is a policy of the account of the
    role. No part of such a name is empty or holds a comma, * or a control
    character, see one_object_name(). The name comes back without the white
    space around it, or as None with the reason.
    """
    if policy is None or not policy.strip():
        return None, "it is empty"
    # an entry with a stray comma is the name next to the comma
    policy = removed_object_name(policy) or policy
    if one_object_name(policy) is None:
        if "," in policy or "*" in policy:
            return None, LIST_OR_PATTERN
        return None, "it holds a control character"
    owner, slash, name = policy.rpartition("/")
    realm, separator, account = owner.rpartition("::")
    parts = [name] + ([account] if slash else []) + ([realm] if separator else [])
    if [part for part in parts if not part.strip()]:
        return None, "a part of the name is empty"
    return policy.strip(), ""


def _policies_to_detach(module):
    """Return remove_access_policies without the entries that name no policy.

    A policy that no entry can name is not attached to the role, so such an
    entry is left out and the others are detached. One warning shows the
    entries left out, as given, and says that nothing was removed for them.
    Nothing is read for this, so it is settled before the array is
    contacted and check mode agrees with a run. An option that is not given
    stays None.
    """
    policies = module.params["remove_access_policies"]
    if policies is None:
        return None
    names = []
    left_out = {}
    for policy in policies:
        name, reason = _one_policy_name(policy)
        if name is None:
            left_out.setdefault(reason, []).append(repr(policy))
        else:
            names.append(name)
    if left_out:
        module.warn(
            "remove_access_policies entries left out, none is the name of one "
            "object: {0}. Nothing was removed for them.".format(
                "; ".join(
                    "{0} ({1})".format(", ".join(entries), reason)
                    for reason, entries in left_out.items()
                )
            )
        )
    return names


def _use_stored_spelling(module, key, stored):
    """Take the array's spelling of a name given in another case.

    The array finds an account or a role by name without regard to case,
    but it attaches a policy only to a role named exactly as it stores it.
    Once the object is found, every later request uses the stored name.
    """
    if stored and str(stored).lower() == module.params[key].lower():
        module.params[key] = str(stored)


def _qualify_policy(module, policy):
    """Built-in and account/policy names pass through; bare names get the account."""
    if "/" in policy:
        return policy
    return module.params["account"] + "/" + policy


def _not_found(res):
    """True when a lookup by name failed only because the object is missing."""
    return "does not exist" in str(get_error_message(res)).lower()


def _get_account(module, blade):
    """Return the object store account that owns the role, or None.

    This is the first request of every task. A context that names no array
    of the fleet is reported as that.
    """
    account = module.params["account"]
    res = blade.get_object_store_accounts(names=[account], **_context_kwargs(module))
    if res.status_code == 200:
        items = list(res.items)
        return items[0] if items else None
    if not _not_found(res):
        module.fail_json(
            msg=context_not_in_fleet(res, module.params["context"])
            or "Failed to look up object store account {0}. Error: {1}".format(
                account, get_error_message(res)
            )
        )
    return None


def _get_role(module, blade):
    role_name = _full_role_name(module)
    res = blade.get_object_store_roles(names=[role_name], **_context_kwargs(module))
    if res.status_code == 200:
        items = list(res.items)
        return items[0] if items else None
    if not _not_found(res):
        module.fail_json(
            msg="Failed to look up object store role {0}. Error: {1}".format(
                role_name, get_error_message(res)
            )
        )
    return None


def _get_attached_policies(module, blade):
    role_name = _full_role_name(module)
    res = blade.get_object_store_roles_object_store_access_policies(
        member_names=[role_name], **_context_kwargs(module)
    )
    if res.status_code != 200:
        module.fail_json(
            msg="Failed to list access policies for role {0}. Error: {1}".format(
                role_name, get_error_message(res)
            )
        )
    return [link.policy.name for link in list(res.items)]


def _realm_hint(module, policy):
    """Hint for a policy named account/policy when the account is realm::account."""
    account = module.params["account"]
    short = account.rpartition("::")[2]
    if short != account and policy.lower().startswith(short.lower() + "/"):
        return " Policies of the account {0} are named {0}/policy.".format(account)
    return ""


def _check_policies_usable(module, blade, account, policies, to_attach):
    """Fail unless every policy to attach exists and can be used by the role.

    Returns the name the array gives each policy, keyed by the name asked
    for. The array resolves a name without regard to case, so a policy asked
    for in another spelling is the policy the array answers with.

    The array lets a role use the built-in policies, which belong to no
    account, and the policies of its own account. A policy of any other
    account, inside or outside a realm, is refused with "Cannot add policy
    to role in a different account." The owning account is compared by ID.
    Names are compared, without regard to case as the array resolves them,
    only when an ID is missing.

    A policy that is not in to_attach is one to detach. One that does not
    exist, or that belongs to another account, is not attached to the role:
    it is left out of the names returned and nothing is detached for it.
    """
    account_name = module.params["account"]
    account_id = getattr(account, "id", None)
    account_names = [
        name.lower() for name in (account_name, getattr(account, "name", None)) if name
    ]
    names = {}
    for policy in policies:
        res = blade.get_object_store_access_policies(
            names=[policy], **_context_kwargs(module)
        )
        if res.status_code != 200 and not _not_found(res):
            module.fail_json(
                msg="Failed to look up access policy {0}. Error: {1}".format(
                    policy, get_error_message(res)
                )
            )
        items = list(res.items) if res.status_code == 200 else []
        detaching = policy not in to_attach
        if not items:
            if detaching:
                continue
            module.fail_json(
                msg="Access policy {0} does not exist.{1}".format(
                    policy, _realm_hint(module, policy)
                )
            )
        owner = getattr(items[0], "account", None)
        owner_id = getattr(owner, "id", None)
        owner_name = getattr(owner, "name", None)
        if owner_id and account_id:
            foreign = owner_id != account_id
        else:
            foreign = bool(owner_name) and owner_name.lower() not in account_names
        if foreign:
            if detaching:
                continue
            module.fail_json(
                msg=(
                    "Access policy {0} belongs to object store account {1}, "
                    "not to {2}. A role can only use the built-in policies "
                    "and the policies of its own account ({2}/policy)."
                ).format(policy, owner_name or owner_id, account_name)
            )
        names[policy] = getattr(items[0], "name", None) or policy
    return names


def _requested_policies(module, key, names=None):
    """Qualified, de-duplicated policy names from a list parameter.

    names maps a requested name to the name the array gives that policy.
    """
    names = names or {}
    qualified = [
        _qualify_policy(module, policy) for policy in (module.params[key] or [])
    ]
    return _dedupe([names.get(policy, policy) for policy in qualified])


def _desired_policy_changes(module, current, names=None):
    """Return (to_attach, to_detach) from the parameters and the attached list.

    With names, the requested policies are compared under the names the
    array gives them, which is how the attached list spells them.
    """
    wanted = _requested_policies(module, "access_policies", names)
    unwanted = _requested_policies(module, "remove_access_policies", names)
    clash = [policy for policy in wanted if policy in unwanted]
    if clash:
        module.fail_json(
            msg=(
                "Access policies {0} are listed in both access_policies "
                "and remove_access_policies."
            ).format(", ".join(clash))
        )
    if module.params["exclusive"]:
        unwanted.extend(
            [
                policy
                for policy in current
                if policy not in wanted and policy not in unwanted
            ]
        )
    to_attach = [policy for policy in wanted if policy not in current]
    to_detach = [policy for policy in unwanted if policy in current]
    return to_attach, to_detach


def _policies_to_validate(module, current, to_attach):
    """Names that are looked up before anything is written.

    Policies to attach must exist. The names in remove_access_policies that
    are not attached are looked up as well: the array resolves a name
    without regard to case, so such a name can be an attached policy in
    another spelling. One that does not exist is not attached.
    """
    unattached = [
        policy
        for policy in _requested_policies(module, "remove_access_policies")
        if policy not in current
    ]
    return to_attach + unattached


def _apply_policy_changes(module, blade, to_attach, to_detach):
    """Attach and detach the given policies; return True if anything changed."""
    changed = False
    role_name = _full_role_name(module)
    ctx = _context_kwargs(module)
    for policy in to_attach:
        changed = True
        if not module.check_mode:
            res = blade.post_object_store_roles_object_store_access_policies(
                member_names=[role_name], policy_names=[policy], **ctx
            )
            if res.status_code != 200:
                module.fail_json(
                    msg="Failed to attach access policy {0} to role {1}. Error: {2}".format(
                        policy, role_name, get_error_message(res)
                    )
                )
    for policy in to_detach:
        changed = True
        if not module.check_mode:
            res = blade.delete_object_store_roles_object_store_access_policies(
                member_names=[role_name], policy_names=[policy], **ctx
            )
            if res.status_code != 200:
                module.fail_json(
                    msg="Failed to detach access policy {0} from role {1}. Error: {2}".format(
                        policy, role_name, get_error_message(res)
                    )
                )
    return changed


def _role_facts(module, role, policies):
    account = getattr(role, "account", None)
    entities = getattr(role, "trusted_entities", None)
    if not isinstance(entities, list):
        entities = []
    return {
        "name": getattr(role, "name", None) or _full_role_name(module),
        "account": getattr(account, "name", None) or module.params["account"],
        "prn": getattr(role, "prn", None),
        "max_session_duration": getattr(role, "max_session_duration", None),
        "trusted_entities": [getattr(entity, "name", None) for entity in entities],
        "access_policies": policies,
    }


def create_role(module, blade, account, duration_ms):
    changed = True
    role_name = _full_role_name(module)
    wanted, _unused = _desired_policy_changes(module, [])
    names = _check_policies_usable(
        module, blade, account, _policies_to_validate(module, [], wanted), wanted
    )
    wanted, _unused = _desired_policy_changes(module, [], names)
    if module.check_mode:
        module.exit_json(
            changed=changed,
            role={
                "name": role_name,
                "account": module.params["account"],
                "prn": None,
                "max_session_duration": (
                    duration_ms if duration_ms is not None else MIN_SESSION_MS
                ),
                "trusted_entities": [],
                "access_policies": wanted,
            },
        )
    if duration_ms is not None:
        body = ObjectStoreRolePost(max_session_duration=duration_ms)
    else:
        body = ObjectStoreRolePost()
    res = blade.post_object_store_roles(
        names=[role_name], object_store_role=body, **_context_kwargs(module)
    )
    if res.status_code != 200:
        module.fail_json(
            msg="Failed to create object store role {0}. Error: {1}".format(
                role_name, get_error_message(res)
            )
        )
    _apply_policy_changes(module, blade, wanted, [])
    role = _get_role(module, blade)
    policies = _get_attached_policies(module, blade)
    module.exit_json(changed=changed, role=_role_facts(module, role, policies))


def update_role(module, blade, account, role, duration_ms):
    changed = False
    role_name = _full_role_name(module)
    current_policies = _get_attached_policies(module, blade)
    to_attach, _unused = _desired_policy_changes(module, current_policies)
    names = _check_policies_usable(
        module,
        blade,
        account,
        _policies_to_validate(module, current_policies, to_attach),
        to_attach,
    )
    # A name the array resolves to an attached policy is that policy: it is
    # not attached again, and it is the one a removal detaches.
    to_attach, to_detach = _desired_policy_changes(module, current_policies, names)
    if duration_ms is not None and duration_ms != getattr(
        role, "max_session_duration", None
    ):
        changed = True
        if not module.check_mode:
            res = blade.patch_object_store_roles(
                names=[role_name],
                object_store_role=ObjectStoreRole(max_session_duration=duration_ms),
                **_context_kwargs(module),
            )
            if res.status_code != 200:
                module.fail_json(
                    msg="Failed to update object store role {0}. Error: {1}".format(
                        role_name, get_error_message(res)
                    )
                )
    if _apply_policy_changes(module, blade, to_attach, to_detach):
        changed = True
    if changed and not module.check_mode:
        role = _get_role(module, blade)
        policies = _get_attached_policies(module, blade)
        facts = _role_facts(module, role, policies)
    else:
        policies = [
            policy for policy in current_policies if policy not in to_detach
        ] + to_attach
        facts = _role_facts(module, role, policies)
        if duration_ms is not None:
            facts["max_session_duration"] = duration_ms
    module.exit_json(changed=changed, role=facts)


def delete_role(module, blade):
    changed = True
    role_name = _full_role_name(module)
    if not module.check_mode:
        res = blade.delete_object_store_roles(
            names=[role_name], **_context_kwargs(module)
        )
        if res.status_code != 200:
            module.fail_json(
                msg="Failed to delete object store role {0}. Error: {1}".format(
                    role_name, get_error_message(res)
                )
            )
    module.exit_json(changed=changed)


def main():
    argument_spec = purefb_argument_spec()
    argument_spec.update(
        dict(
            name=dict(type="str", required=True),
            account=dict(type="str", required=True),
            state=dict(type="str", default="present", choices=["absent", "present"]),
            max_session_duration=dict(type="str"),
            access_policies=dict(type="list", elements="str"),
            remove_access_policies=dict(type="list", elements="str"),
            exclusive=dict(type="bool", default=False),
            context=dict(type="str", default=""),
        )
    )

    module = AnsibleModule(argument_spec, supports_check_mode=True)

    if not HAS_PYPURECLIENT:
        module.fail_json(msg="py-pure-client sdk is required for this module")

    state = module.params["state"]
    # No account and no role has a name that is empty or holds a comma, * or
    # a control character. For state=absent such a role is absent, which is
    # settled before the array is contacted. Any other state is left alone.
    # The array drops an empty entry of a list of names, so a name with a
    # stray comma is that name: a removing task goes on with it.
    use_removed_object_name(module, ["name", "account"])
    absent_unless_one_object_name(module, _name_parts(module))
    _check_role_name(module)
    if state == "absent":
        # the array ignores the blanks around a name; the name of the role
        # is put together from its parts
        for option in ("account", "name"):
            module.params[option] = module.params[option].strip()
    else:
        # a task that creates or changes names one account, one role and
        # one policy per entry
        _check_one_names(module)
        # likewise settled from the task alone: an entry that names no
        # policy has nothing to detach
        module.params["remove_access_policies"] = _policies_to_detach(module)

    blade = get_system(module)
    api_version = get_rest_api_version(blade)
    if LooseVersion(MIN_REQUIRED_API_VERSION) > LooseVersion(api_version):
        if state == "absent" and not module.params["context"]:
            # an array of this version has no object store role to delete
            module.exit_json(changed=False)
        module.fail_json(
            msg=(
                "FlashBlade REST version not supported. "
                "Minimum version required: {0} (Purity//FB 4.5.6+)"
            ).format(MIN_REQUIRED_API_VERSION)
        )

    if not module.params["context"]:
        # If no context is provided set the context to the local array name
        fleet_res = blade.get_fleets()
        if fleet_res.status_code == 200 and list(fleet_res.items):
            module.params["context"] = local_array_name(module, blade)

    duration_ms = None
    if state == "present" and module.params["max_session_duration"] is not None:
        duration_ms = _duration_to_ms(module, module.params["max_session_duration"])

    account = _get_account(module, blade)
    if account is None:
        if state == "absent":
            module.exit_json(changed=False)
        module.fail_json(
            msg="Object store account {0} does not exist.".format(
                module.params["account"]
            )
        )
    _use_stored_spelling(module, "account", getattr(account, "name", None))

    role = _get_role(module, blade)
    if role:
        _use_stored_spelling(
            module, "name", str(getattr(role, "name", "")).rpartition("/")[2]
        )
    if state == "absent":
        if role:
            delete_role(module, blade)
        module.exit_json(changed=False)
    if role:
        update_role(module, blade, account, role, duration_ms)
    create_role(module, blade, account, duration_ms)


if __name__ == "__main__":
    main()
