#!/usr/bin/python
# -*- coding: utf-8 -*-

# (c) 2026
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
module: purefb_s3_export_policy
version_added: '1.26.0'
short_description: Manage FlashBlade S3 Export Policies
description:
- Create, update, rename or delete FlashBlade S3 Export Policies and their rules.
- An S3 export policy is a reusable object-store policy that controls which
  buckets in an object-store account are visible for S3 through an
  object-store account export.
- The policy shell (name, enabled flag, inline rules) is managed via the
  C(/s3-export-policies) endpoint. The set of rules is reconciled against
  the C(/s3-export-policies/rules) sub-resource on update.
author:
- Everpure Ansible Team (@sdodsley) <pure-ansible-team@everpuredata.com>
options:
  name:
    description:
    - Name of the S3 export policy.
    - A policy in a realm is named C(realm::policy). The realm is part of
      the name and is set when the policy is created.
    - A realm-scoped administrator must use the realm-qualified name; a
      bare name is not placed in, or resolved to, the administrator's realm.
    - A task names one policy. A I(name) or a I(rename) that holds a comma
      or a C(*), which the array reads as a list of names or as a pattern,
      is refused. For I(state=absent) see I(state).
    type: str
    required: true
  state:
    description:
    - Define whether the S3 export policy should exist or not.
    - With I(state=absent) a policy that does not exist reports no change. A
      I(name) that no policy can have, which is one that is empty or holds a
      comma or C(*), reports no change with a warning, and nothing is deleted.
    default: present
    choices: [ absent, present ]
    type: str
  enabled:
    description:
    - If C(true) the policy is enabled.
    - Defaults to C(true) on creation if not specified.
    type: bool
  rename:
    description:
    - New name for the S3 export policy.
    - Only takes effect when the policy already exists. If I(name) no
      longer exists but a policy with the new name exists in the same
      realm, or outside of any realm for a policy that is not in one, the
      rename is treated as already applied and that policy is managed
      under its new name.
    - A policy cannot be moved into or out of a realm with I(rename). For
      a policy in a realm give the new name as C(realm::policy) with the
      realm of I(name), or as a bare name, which is taken as a name in that
      realm. A new name in another realm, or a realm on the new name of a
      policy that is not in one, is refused.
    - The rename is refused when another policy already has the new name.
      The array matches names without regard to case, so a new name that
      differs from the name of the policy only in case is refused as well.
    - Ignored when I(state=absent).
    type: str
  rules:
    description:
    - Ordered list of rules to apply to the policy.
    - When supplied on create, rules are materialised in a single round trip.
    - When supplied on update, rules are reconciled against the current
      state - missing rules are added, divergent rules are patched, and
      rules not in this list are removed.
    - Omit this option entirely to leave existing rules untouched.
    type: list
    elements: dict
    suboptions:
      name:
        description:
        - Name of the rule. Used as the idempotency key.
        - A rule of the policy is found by its name without regard to letter
          case and to blanks around the name, as the array matches names. It
          is changed under the name the array holds.
        - A name that holds a comma or a C(*), which the array reads as a
          list of names or as a pattern, is refused.
        type: str
        required: true
      actions:
        description:
        - List of actions granted by this rule.
        - Currently only C(pure:S3Access) is supported.
        type: list
        elements: str
      effect:
        description:
        - Effect of this rule.
        type: str
        choices: [ allow, deny ]
      resources:
        description:
        - List of bucket resources from the account that this rule applies to.
        - Glob patterns are supported (for example C(my-bucket*) or C(*)).
        type: list
        elements: str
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
- name: Create an S3 export policy with two rules
  everpure.flashblade.purefb_s3_export_policy:
    name: my_export_policy
    enabled: true
    rules:
      - name: allow_all_buckets
        actions:
          - "pure:S3Access"
        effect: allow
        resources:
          - "*"
      - name: deny_finance
        actions:
          - "pure:S3Access"
        effect: deny
        resources:
          - "finance-*"
    fb_url: 10.10.10.2
    api_token: T-68618f31-0c9e-4e57-aa44-5306a2cf10e3

- name: Disable an existing S3 export policy
  everpure.flashblade.purefb_s3_export_policy:
    name: my_export_policy
    enabled: false
    fb_url: 10.10.10.2
    api_token: T-68618f31-0c9e-4e57-aa44-5306a2cf10e3

- name: Rename an S3 export policy
  everpure.flashblade.purefb_s3_export_policy:
    name: my_export_policy
    rename: tenant_a_export_policy
    fb_url: 10.10.10.2
    api_token: T-68618f31-0c9e-4e57-aa44-5306a2cf10e3

- name: Delete an S3 export policy
  everpure.flashblade.purefb_s3_export_policy:
    name: tenant_a_export_policy
    state: absent
    fb_url: 10.10.10.2
    api_token: T-68618f31-0c9e-4e57-aa44-5306a2cf10e3

- name: Create an S3 export policy in realm tenant1
  everpure.flashblade.purefb_s3_export_policy:
    name: tenant1::my_export_policy
    rules:
      - name: allow_all_buckets
        actions:
          - "pure:S3Access"
        effect: allow
        resources:
          - "*"
    fb_url: 10.10.10.2
    api_token: T-68618f31-0c9e-4e57-aa44-5306a2cf10e3

- name: Rename a policy in realm tenant1 to tenant1::tenant_a_export_policy
  everpure.flashblade.purefb_s3_export_policy:
    name: tenant1::my_export_policy
    rename: tenant_a_export_policy
    fb_url: 10.10.10.2
    api_token: T-68618f31-0c9e-4e57-aa44-5306a2cf10e3
"""

RETURN = r"""
"""

HAS_PYPURECLIENT = True
try:
    from pypureclient.flashblade import (
        S3ExportPolicyPost,
        S3ExportPolicyPatch,
        S3ExportPolicyRulePost,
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
    one_object_name,
    same_object_name,
)
from ansible_collections.everpure.flashblade.plugins.module_utils.version import (
    LooseVersion,
)

MIN_REQUIRED_API_VERSION = "2.20"


def _context_kwargs(module):
    """Build context_names kwargs only when a context is supplied."""
    if module.params["context"]:
        return {"context_names": [module.params["context"]]}
    return {}


def _realm(name):
    """Return the realm of a realm::name name, empty for a name without one."""
    if name and "::" in name:
        return name.rpartition("::")[0]
    return ""


def _leaf(name):
    """Return a name without its realm."""
    if name and "::" in name:
        return name.rpartition("::")[2]
    return name or ""


def _name_parts(name):
    """Return the parts of the name of a policy, each under the label a
    warning gives it.

    A policy in a realm is named realm::policy. Each part has to be a name:
    an empty part is hidden by the other when the whole name is looked at.
    """
    realm, separator, policy = name.rpartition("::")
    if separator:
        return {"realm in name": realm, "name": policy}
    return {"name": name}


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


def _check_one_name(module, option):
    """Fail when the value of option holds a comma or a *.

    The array reads a comma as a separator of names and * as a pattern. A
    lookup of such a value can be answered with more than one policy, the
    first of which would be taken for the policy of the task: its rules
    would be reconciled and it would be changed or renamed. No policy name
    holds a comma or a *, so neither is sent.
    """
    value = module.params[option]
    if value and "," in value:
        module.fail_json(
            msg=(
                "{0} {1} holds a comma, which the array reads as a separator "
                "of names. Give the name of one S3 export policy."
            ).format(option, value)
        )
    if value and "*" in value:
        module.fail_json(
            msg=(
                "{0} {1} holds a *, which the array reads as a pattern. "
                "Give the name of one S3 export policy."
            ).format(option, value)
        )


def _check_rule_names(module):
    """Fail when the name of a rule of the task holds a comma, a * or a
    control character.

    The rules of the task are compared with the rules of the policy by
    name, and the rules that the task does not list are removed. The array
    reads a comma in the name of a rule as a separator of names and has no
    rule with a * in its name, so such a name never matches a rule of the
    policy: the task would ask for a rule the array cannot hold and for the
    removal of the rules it has. The names of the task alone decide this,
    so it is settled before the array is contacted and check mode agrees
    with a real run. An empty name is left to the array.
    """
    for rule in module.params["rules"] or []:
        name = rule.get("name")
        if not name or not name.strip() or one_object_name(name) is not None:
            continue
        if "," in name:
            reason = "holds a comma, which the array reads as a separator of names"
        elif "*" in name:
            reason = "holds a *, which the array reads as a pattern"
        else:
            name = repr(name)
            reason = "holds a control character"
        module.fail_json(
            msg="rules name {0} {1}. Give the name of one rule.".format(name, reason)
        )


def _stored_rule_name(name, current_by_name):
    """Return the name under which the policy holds the rule called name.

    The array matches the name of a rule without regard to letter case and
    to the blanks around it, and holds the name as it was first given. A
    rule of the task is the rule of the policy that has the same name in
    that sense: it is compared with it and changed under the name the
    array holds. It is not sent as a new rule, which the array refuses,
    and it is not among the rules to remove. None for a rule the policy
    does not hold.
    """
    if name in current_by_name:
        return name
    for stored in current_by_name:
        if same_object_name(stored, name):
            return stored
    return None


def _resolve_rename(module):
    """Return the new name in the scope of the policy, or None without rename.

    A policy is in a realm when it is named realm::policy, and a rename
    cannot move it: the array refuses a new name whose realm is not the
    realm of the policy ("Realm can't be changed with rename."), a bare new
    name for a policy in a realm included. This is settled here, before any
    read or write, so check mode agrees with a real run and the lookup for a
    rename that an earlier run already applied can only find a policy in the
    scope of name. A bare new name for a policy in a realm is taken as a
    name in that realm. The array matches names without regard to case, so
    the realms are compared that way.
    """
    rename = module.params["rename"]
    if not rename:
        return None
    name = module.params["name"]
    realm = _realm(name)
    if "::" in rename and _realm(rename).lower() != realm.lower():
        module.fail_json(
            msg=(
                "Cannot rename S3 export policy {0} to {1}: a rename cannot "
                "move a policy into or out of a realm. Give the new name "
                "without a realm{2}."
            ).format(
                name,
                rename,
                " or as {0}::<name>".format(realm) if realm else "",
            )
        )
    if realm:
        return "{0}::{1}".format(realm, _leaf(rename))
    return rename


def _normalize_rule(rule):
    """Normalize a desired-rule dict for order-insensitive comparison."""
    return {
        "name": rule.get("name"),
        "actions": sorted(rule.get("actions") or []),
        "effect": rule.get("effect"),
        "resources": sorted(rule.get("resources") or []),
    }


def _normalize_existing_rule(rule_obj):
    """Normalize a rule object returned by the SDK for comparison."""
    return {
        "name": getattr(rule_obj, "name", None),
        "actions": sorted(list(getattr(rule_obj, "actions", None) or [])),
        "effect": getattr(rule_obj, "effect", None),
        "resources": sorted(list(getattr(rule_obj, "resources", None) or [])),
    }


def _get_policy_by_name(module, blade, name):
    """Return the policy object called name, or None.

    A missing policy is itself an error answer ("S3 export policy does not
    exist."), so only that answer reads as None. Any other failed read
    fails the task with the message of the array, so that it is never taken
    for a missing policy, which would lead to a create or to the lookup of
    the new name of a rename. A context that names no array of the fleet is
    reported as that.
    """
    res = blade.get_s3_export_policies(names=[name], **_context_kwargs(module))
    if res.status_code == 200:
        items = list(res.items)
        return items[0] if items else None
    error = get_error_message(res)
    if "does not exist" in str(error).lower():
        return None
    module.fail_json(
        msg=context_not_in_fleet(res, module.params["context"])
        or "Failed to read S3 export policy {0}. Error: {1}".format(name, error)
    )


def _get_policy(module, blade):
    """Return the existing policy object or None."""
    return _get_policy_by_name(module, blade, module.params["name"])


def _get_policy_rules(module, blade):
    """Return the list of existing rule objects for the policy."""
    res = blade.get_s3_export_policies_rules(
        policy_names=[module.params["name"]], **_context_kwargs(module)
    )
    if res.status_code != 200:
        # an unread rule list is not an empty one: nothing may be added or
        # left in place on the strength of it
        module.fail_json(
            msg="Failed to read the rules of S3 export policy {0}. Error: {1}".format(
                module.params["name"], get_error_message(res)
            )
        )
    return list(res.items)


def _reconcile_rules(module, blade, desired_rules):
    """Add/modify/remove rules to match desired_rules. Returns True if changed."""
    current_rules = _get_policy_rules(module, blade)
    current_by_name = {
        getattr(r, "name", None): _normalize_existing_rule(r) for r in current_rules
    }
    desired_by_name = {}
    for rule in desired_rules:
        # a rule the policy holds goes by the name the array returned for it
        name = _stored_rule_name(rule["name"], current_by_name) or rule["name"]
        desired_by_name[name] = dict(_normalize_rule(rule), name=name)

    to_add = [n for n in desired_by_name if n not in current_by_name]
    to_remove = [n for n in current_by_name if n not in desired_by_name]
    to_modify = [
        n
        for n in desired_by_name
        if n in current_by_name and desired_by_name[n] != current_by_name[n]
    ]

    if not (to_add or to_remove or to_modify):
        return False

    if module.check_mode:
        return True

    for name in to_add:
        d = desired_by_name[name]
        res = blade.post_s3_export_policies_rules(
            names=[name],
            policy_names=[module.params["name"]],
            rule=S3ExportPolicyRulePost(
                actions=d["actions"] or None,
                effect=d["effect"],
                resources=d["resources"] or None,
            ),
            **_context_kwargs(module),
        )
        if res.status_code != 200:
            module.fail_json(
                msg="Failed to add rule {0} to S3 export policy {1}. Error: {2}".format(
                    name, module.params["name"], get_error_message(res)
                )
            )

    for name in to_modify:
        d = desired_by_name[name]
        res = blade.patch_s3_export_policies_rules(
            names=[name],
            policy_names=[module.params["name"]],
            rule=S3ExportPolicyRulePost(
                actions=d["actions"] or None,
                effect=d["effect"],
                resources=d["resources"] or None,
            ),
            **_context_kwargs(module),
        )
        if res.status_code != 200:
            module.fail_json(
                msg="Failed to update rule {0} on S3 export policy {1}. Error: {2}".format(
                    name, module.params["name"], get_error_message(res)
                )
            )

    removed = []
    for name in to_remove:
        # the array takes the name of one rule per request
        res = blade.delete_s3_export_policies_rules(
            names=[name],
            policy_names=[module.params["name"]],
            **_context_kwargs(module),
        )
        if res.status_code != 200:
            msg = "Failed to remove rules {0} from S3 export policy {1}. Error: {2}".format(
                [name], module.params["name"], get_error_message(res)
            )
            if len(to_remove) > 1:
                # each removal is a request of its own: say how far they got
                msg = (
                    "{0}. Rules removed before it: {1}. Rules not removed: {2}.".format(
                        str(msg).rstrip("."),
                        ", ".join(removed) or "none",
                        ", ".join(to_remove[len(removed) :]),
                    )
                )
            module.fail_json(msg=msg)
        removed.append(name)

    return True


def delete_policy(module, blade):
    """Delete an S3 export policy."""
    changed = True
    if not module.check_mode:
        res = blade.delete_s3_export_policies(
            names=[module.params["name"]], **_context_kwargs(module)
        )
        if res.status_code != 200:
            module.fail_json(
                msg="Failed to delete S3 export policy {0}. Error: {1}".format(
                    module.params["name"], get_error_message(res)
                )
            )
    module.exit_json(changed=changed)


def create_policy(module, blade):
    """Create a new S3 export policy."""
    changed = True
    policy_kwargs = {}
    if module.params["enabled"] is not None:
        policy_kwargs["enabled"] = module.params["enabled"]
    if module.params["rules"]:
        policy_kwargs["rules"] = [
            {
                "name": r["name"],
                "actions": r.get("actions"),
                "effect": r.get("effect"),
                "resources": r.get("resources"),
            }
            for r in module.params["rules"]
        ]
    if not module.check_mode:
        res = blade.post_s3_export_policies(
            names=[module.params["name"]],
            policy=S3ExportPolicyPost(**policy_kwargs),
            **_context_kwargs(module),
        )
        if res.status_code != 200:
            module.fail_json(
                msg="Failed to create S3 export policy {0}. Error: {1}".format(
                    module.params["name"], get_error_message(res)
                )
            )
    module.exit_json(changed=changed)


def update_policy(module, blade, policy, new_name=None):
    """Update an existing S3 export policy and rename it to new_name, if set."""
    changed = False

    if module.params["rules"] is not None:
        # Reconcile the rules first, under the policy's current name. A rename
        # (if any) is applied afterwards so the rule calls address a name that
        # still exists.
        if _reconcile_rules(module, blade, module.params["rules"]):
            changed = True

    patch_kwargs = {}

    if module.params["enabled"] is not None and module.params["enabled"] != getattr(
        policy, "enabled", None
    ):
        patch_kwargs["enabled"] = module.params["enabled"]

    if new_name:
        patch_kwargs["name"] = new_name

    if patch_kwargs:
        changed = True
        if not module.check_mode:
            res = blade.patch_s3_export_policies(
                names=[module.params["name"]],
                policy=S3ExportPolicyPatch(**patch_kwargs),
                **_context_kwargs(module),
            )
            if res.status_code != 200:
                module.fail_json(
                    msg="Failed to update S3 export policy {0}. Error: {1}".format(
                        module.params["name"], get_error_message(res)
                    )
                )

    module.exit_json(changed=changed)


def main():
    argument_spec = purefb_argument_spec()
    argument_spec.update(
        dict(
            state=dict(type="str", default="present", choices=["absent", "present"]),
            name=dict(type="str", required=True),
            enabled=dict(type="bool"),
            rename=dict(type="str"),
            rules=dict(
                type="list",
                elements="dict",
                options=dict(
                    name=dict(type="str", required=True),
                    actions=dict(type="list", elements="str"),
                    effect=dict(type="str", choices=["allow", "deny"]),
                    resources=dict(type="list", elements="str"),
                ),
            ),
            context=dict(type="str", default=""),
        )
    )

    module = AnsibleModule(argument_spec, supports_check_mode=True)

    if not HAS_PYPURECLIENT:
        module.fail_json(msg="py-pure-client sdk is required for this module")

    state = module.params["state"]
    # No policy has a name that is empty or holds a comma, * or a control
    # character, in either part of realm::policy. For state=absent such a
    # policy is absent, which is settled before the array is contacted. Any
    # other state is left alone.
    absent_unless_one_object_name(module, _name_parts(module.params["name"]))
    if state == "absent":
        # the array ignores the blanks around a name
        module.params["name"] = module.params["name"].strip()
    else:
        # rules belongs to state=present only: with state=absent it is ignored
        _check_rule_names(module)

    blade = get_system(module)
    api_version = get_rest_api_version(blade)
    if LooseVersion(MIN_REQUIRED_API_VERSION) > LooseVersion(api_version):
        if state == "absent" and not module.params["context"]:
            # an array of this version has no S3 export policy to delete
            module.exit_json(changed=False)
        module.fail_json(
            msg="FlashBlade REST version not supported. "
            "Minimum version required: {0}".format(MIN_REQUIRED_API_VERSION)
        )

    if not module.params["context"]:
        # Only default the context to the local array name when this array is a
        # member of a fleet. A standalone array rejects any fleet context
        # ("Cannot find array in fleet: not in a fleet"), so leave context
        # unset - no context_names is then sent.
        fleet_res = blade.get_fleets()
        if fleet_res.status_code == 200 and list(fleet_res.items):
            module.params["context"] = _local_array_name(module, blade)

    name = module.params["name"]
    _check_one_name(module, "name")
    # rename belongs to state=present only: with state=absent it is ignored,
    # so a task that removes a policy never acts on the policy called rename
    new_name = None
    if state == "present":
        _check_one_name(module, "rename")
        new_name = _resolve_rename(module)
    policy = _get_policy(module, blade)
    rename_to = None

    if new_name and policy is None:
        # The rename may already have happened on an earlier run: if a policy
        # with the new name exists, manage it under that name and treat the
        # rename as done, so a repeated rename task is idempotent.
        # _resolve_rename has put the new name in the realm of name, so a
        # policy with that name in another scope is never picked up.
        policy = _get_policy_by_name(module, blade, new_name)
        if policy is None:
            module.fail_json(
                msg=(
                    "Cannot rename S3 export policy {0}: policy does not "
                    "exist, and neither does a policy named {1}."
                ).format(name, new_name)
            )
        module.params["name"] = new_name
        new_name = None

    if policy is not None and isinstance(getattr(policy, "name", None), str):
        # The array matches names without regard to case and returns the
        # name as it is stored: from here on the policy goes by that name.
        module.params["name"] = policy.name or module.params["name"]

    if new_name and _leaf(new_name) != _leaf(module.params["name"]):
        # Every refusal of the rename is decided here, before the rules are
        # reconciled and in check mode too.
        if _leaf(new_name).lower() == _leaf(module.params["name"]).lower():
            # the array answers this with "Policy already exists."
            module.fail_json(
                msg=(
                    "Cannot rename S3 export policy {0} to {1}: the new name "
                    "differs from the name of the policy only in case. The "
                    "array matches names without regard to case and does "
                    "not rename a policy to its own name."
                ).format(name, new_name)
            )
        if _get_policy_by_name(module, blade, new_name) is not None:
            module.fail_json(
                msg=(
                    "Cannot rename S3 export policy {0} to {1}: an S3 export "
                    "policy named {1} already exists."
                ).format(name, new_name)
            )
        # The array compares the realm of the new name with the realm as it
        # is stored, letter case included, so the new name takes the realm
        # from the name the array returned.
        rename_to = new_name
        if _realm(module.params["name"]):
            rename_to = "{0}::{1}".format(
                _realm(module.params["name"]), _leaf(new_name)
            )

    if state == "present" and policy is None:
        create_policy(module, blade)
    elif state == "present" and policy is not None:
        update_policy(module, blade, policy, rename_to)
    elif state == "absent" and policy is not None:
        delete_policy(module, blade)

    module.exit_json(changed=False)


if __name__ == "__main__":
    main()
