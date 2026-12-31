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
module: purefb_userpolicy
version_added: '1.6.0'
short_description: Manage FlashBlade Object Store User Access Policies
description:
- Add or Remove FlashBlade Object Store Access Policies for Account User
- The user of an account in a realm is addressed with I(account) set to
  C(realm::account). A realm-scoped administrator must use the realm-qualified
  name; a bare name is not placed in, or resolved to, the administrator's realm.
author:
- Everpure Ansible Team (@sdodsley) <pure-ansible-team@everpuredata.com>
options:
  name:
    description:
    - Name of the Object Store User
    - The user to have the policy request applied to
    - A task names one user. An I(account) or I(name) with a C(*) or a comma,
      which the array reads as a pattern or as a list of names, is refused.
    - With I(state=absent) no user has such a name, or an empty one, so the
      task reports no change with a warning and nothing is removed.
    type: str
  account:
    description:
    - Name of the Object Store Account associated with the user
    - For an account in a realm use C(realm::account).
    type: str
  state:
    description:
    - Define whether the Access Policy should be added or deleted
    - Option to list all available policies
    - With I(state=absent) a user that the array reports as not existing has
      no policies to remove. The task reports no change and says so in
      C(msg), and the entries of I(policy) are not looked up. The array gives
      that answer for a user, an account and a realm that does not exist.
    - The array gives the same answer for a user that the identity of the
      task is not shown. A realm-scoped administrator is not shown the users
      of accounts outside of its realm, so for such an administrator
      I(state=absent) with an I(account) that names no realm reports no
      change although the user may exist and keeps its policies. With an
      I(account) in a realm that the identity is not shown the task fails.
    default: present
    choices: [ absent, present, show ]
    type: str
  policy:
    description:
    - Policies to added or deleted from the Object Store User
    - Only valid policies can be used
    - Use I(state=show) to see available policies
    - A policy of an account is named C(account/policy), or
      C(realm::account/policy) for an account in a realm. The built-in
      C(pure:policy/...) policies can be used with the users of every account.
    - The user and an account policy must belong to the same account.
    - Each entry names one policy. An entry with a C(*) or a comma, which the
      array reads as a pattern or as a list of names, is refused.
    - A policy that does not exist fails the task, and so does adding a policy
      of another account. Both are found before anything is changed.
    - With I(state=absent) a policy that does not exist is not attached to the
      user, so it is left alone and the other entries are removed. An entry that
      no policy can have as its name, which is one that is empty or holds a
      C(*) or a comma, is left out with a warning.
    type: list
    elements: str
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
- name: List existng ruser access policies for a specific user
  everpure.flashblade.purefb_userpolicy:
    state: show
    account: foo
    name: bar
    fb_url: 10.10.10.2
    api_token: T-68618f31-0c9e-4e57-aa44-5306a2cf10e3
  register: policy_list

- name: List all available user access policies
  everpure.flashblade.purefb_userpolicy:
    state: show
    fb_url: 10.10.10.2
    api_token: T-68618f31-0c9e-4e57-aa44-5306a2cf10e3
  register: policy_list

- name: Add user access policies to account user foo/bar
  everpure.flashblade.purefb_userpolicy:
    name: bar
    account: foo
    policy:
      - pure:policy/bucket-create
      - pure:policy/bucket-delete
    fb_url: 10.10.10.2
    api_token: T-68618f31-0c9e-4e57-aa44-5306a2cf10e3

- name: Add a built-in and an account access policy to user bar of account foo in realm myrealm
  everpure.flashblade.purefb_userpolicy:
    name: bar
    account: myrealm::foo
    policy:
      - pure:policy/object-read
      - myrealm::foo/mypolicy
    fb_url: 10.10.10.2
    api_token: T-68618f31-0c9e-4e57-aa44-5306a2cf10e3

- name: Delete user access policies to account user foo/bar
  everpure.flashblade.purefb_userpolicy:
    name: bar
    account: foo
    policy:
      - pure:policy/bucket-create
      - pure:policy/bucket-delete
    state: absent
    fb_url: 10.10.10.2
    api_token: T-68618f31-0c9e-4e57-aa44-5306a2cf10e3
"""

RETURN = r"""
policy_list:
  description:
  - Returns the list of access policies for a user
  - If no user specified returns all available access policies
  - For I(state=present) and I(state=absent) this is the list the task leaves
    the user with, in check mode the list it would leave.
  - Empty when I(state=absent) names a user that does not exist.
  - Not returned when I(state=absent) ends with a warning because no user or
    no policy can have a name of the task.
  returned: always
  type: list
  elements: str
  sample: ['pure:policy/object-list', 'pure:policy/bucket-list', 'pure:policy/object-read', 'pure:policy/bucket-delete', 'pure:policy/full-access']
"""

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
# Realms arrived with REST 2.19; their read takes a fleet context from 2.24.
REALM_API_VERSION = "2.19"
REALM_CONTEXT_API_VERSION = "2.24"
ONE_NAME = {
    "account": "account must be the name of one Object Store Account",
    "name": "name must be the name of one Object Store User",
    "policy": "Each entry of policy must be the name of one access policy",
}
# Why an entry with a comma or a * is no name, as the name check of the
# collection words it
LIST_OR_PATTERN = "the array reads a comma as a separator of names and * as a pattern"


def _context_kwargs(module, api_version):
    """Return context_names kwargs when a fleet context applies."""
    if (
        LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
        and module.params["context"]
    ):
        return {"context_names": [module.params["context"]]}
    return {}


def _single_names(module):
    """Refuse a name that the array does not read as the name of one object.

    In a request the array reads * in a name as a pattern and a comma as a
    separator of names, so such a name reaches every user or policy that
    matches it, or several at once. A task changes the policies of one user
    and each entry of policy is one policy, so such a name is refused before
    anything is read.
    """
    names = [(option, module.params[option]) for option in ("account", "name")]
    if module.params["state"] != "show":
        names += [("policy", policy) for policy in module.params["policy"] or []]
    for option, value in names:
        if value and ("*" in value or "," in value):
            module.fail_json(
                msg="{0}: in {1} the array reads * as a pattern and a comma as "
                "a separator of names.".format(ONE_NAME[option], value)
            )


def _name_parts(module):
    """Return the parts of the name of the user of the task, each under the
    label a warning gives it.

    The array names a user account/user and an account in a realm
    realm::account. Each part has to be a name: an empty part is hidden by
    the others when the whole name is looked at.
    """
    parts = {"name": module.params["name"]}
    account = module.params["account"]
    realm, separator, leaf = (account or "").rpartition("::")
    if separator:
        parts["realm in account"] = realm
        account = leaf
    parts["account"] = account
    return parts


def _one_policy_name(policy):
    """Return an entry as the name of one access policy, and why it is none.

    A policy is named pure:policy/name, account/policy or
    realm::account/policy. No part of such a name is empty or holds a
    comma, * or a control character, see one_object_name(). The name comes
    back without the white space around it, or as None with the reason.
    """
    if policy is None or not policy.strip():
        return None, "it is empty"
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


def _policies_to_remove(module):
    """Return the entries of policy that can name a policy to remove.

    A policy that no entry can name is not attached to the user, so such an
    entry is left out and the others are removed. One warning shows the
    entries left out, as given, and says that nothing was removed for them.
    Nothing is read for this, so it is settled before the array is
    contacted and check mode agrees with a run.
    """
    names = []
    left_out = {}
    for policy in module.params["policy"] or []:
        name, reason = _one_policy_name(policy)
        if name is None:
            left_out.setdefault(reason, []).append(repr(policy))
        else:
            names.append(name)
    if left_out:
        module.warn(
            "policy entries left out, none is the name of one object: {0}. "
            "Nothing was removed for them.".format(
                "; ".join(
                    "{0} ({1})".format(", ".join(entries), reason)
                    for reason, entries in left_out.items()
                )
            )
        )
    return names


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


def _account_id(obj):
    """Return the id of the account a user or a policy belongs to, or None.

    A built-in policy belongs to no account.
    """
    return getattr(getattr(obj, "account", None), "id", None)


def _get_user(module, blade, username, ctx):
    """Return the object store user, or None when the array says it does not exist.

    The array gives that one answer for a user that does not exist, for the
    user of an account or of a realm that does not exist and for a user the
    identity of the task is not shown. Any other answer without the user
    fails the task. A context that names no array of the fleet is reported
    as that.
    """
    res = blade.get_object_store_users(names=[username], **ctx)
    if res.status_code == 200:
        users = list(res.items)
        if users:
            return users[0]
        reason = "the array answered without the user."
    else:
        reason = get_error_message(res)
        if "does not exist" in reason:
            return None
    module.fail_json(
        msg=context_not_in_fleet(res, module.params["context"])
        or "Failed to get account user {0}. Error: {1}".format(username, reason)
    )


def _check_realm_is_shown(module, blade, username, api_version):
    """Fail when the realm of the account is not shown to the identity of the task.

    The array answers "does not exist" for every user of a realm outside the
    scope of the identity, and lists such a realm as nothing. The user may
    then exist and hold its policies, so the task cannot report that there is
    nothing to remove. A realm that does not exist has no user.
    """
    account = module.params["account"]
    realm = account.split("::")[0] if "::" in account else ""
    if not realm or LooseVersion(REALM_API_VERSION) > LooseVersion(api_version):
        return
    ctx = _context_kwargs(module, api_version)
    if ctx and LooseVersion(REALM_CONTEXT_API_VERSION) > LooseVersion(api_version):
        return
    res = blade.get_realms(names=[realm], **ctx)
    if res.status_code == 200:
        if not list(res.items):
            module.fail_json(
                msg="Account User {0} cannot be looked up: realm {1} is not shown "
                "to the identity of this task.".format(username, realm)
            )
        return
    reason = get_error_message(res)
    if "does not exist" not in reason:
        module.fail_json(
            msg="Failed to get realm {0}. Error: {1}".format(realm, reason)
        )


def _get_policy(module, blade, policy, ctx, removing=False):
    """Return the access policy, or fail with the reason it cannot be read.

    For a task that removes policies from a user a policy that does not
    exist is None: it is not attached to the user.
    """
    res = blade.get_object_store_access_policies(names=[policy], **ctx)
    if res.status_code == 200:
        policies = list(res.items)
        if policies:
            return policies[0]
    else:
        reason = get_error_message(res)
        if "does not exist" not in reason:
            module.fail_json(
                msg="Failed to get access policy {0}. Error: {1}".format(policy, reason)
            )
    if removing:
        return None
    hint = ""
    if (
        "::" in module.params["account"]
        and "::" not in policy
        and not policy.strip().lower().startswith("pure:policy/")
    ):
        hint = " A policy of an account in a realm is named realm::account/policy."
    module.fail_json(msg="Access policy {0} does not exist.{1}".format(policy, hint))


def _wanted_policies(module, blade, ctx, removing=False):
    """Return (name, policy) for every policy of the task, each policy once.

    The array matches names without regard to case, so the id decides whether
    two entries of the task are the same policy. A task that removes
    policies leaves out an entry whose policy does not exist.
    """
    wanted = []
    seen = set()
    for name in module.params["policy"]:
        policy = _get_policy(module, blade, name, ctx, removing)
        if policy is None:
            continue
        if policy.id not in seen:
            seen.add(policy.id)
            wanted.append((name, policy))
    return wanted


def _check_same_account(module, username, user, wanted):
    """Fail when a policy of the task belongs to another account than the user.

    The array refuses such a policy, so the refusal is made before anything is
    written and in check mode too. Built-in policies belong to no account.
    """
    user_account = _account_id(user)
    for name, policy in wanted:
        policy_account = _account_id(policy)
        if user_account and policy_account and policy_account != user_account:
            module.fail_json(
                msg="Access policy {0} cannot be added to account user {1}: the user "
                "and the policy must belong to the same account.".format(name, username)
            )


def _user_policies(module, blade, username, ctx):
    """Return the policy memberships of a user, or fail with the array's reason."""
    res = blade.get_object_store_access_policies_object_store_users(
        member_names=[username], **ctx
    )
    if res.status_code != 200:
        module.fail_json(
            msg="Failed to get access policies for account user {0}. "
            "Error: {1}".format(username, get_error_message(res))
        )
    return list(res.items)


def add_policy(module, blade, user=None):
    """Add a single or list of policies to an account user"""
    ctx = _context_kwargs(module, get_rest_api_version(blade))
    username = module.params["account"] + "/" + module.params["name"]
    # Every read and every refusal comes before the first write: a task that
    # fails has attached nothing, and check mode reports what a run would do.
    wanted = _wanted_policies(module, blade, ctx)
    _check_same_account(module, username, user, wanted)
    members = _user_policies(module, blade, username, ctx)
    attached = set(member.policy.id for member in members)
    missing = [(name, policy) for name, policy in wanted if policy.id not in attached]
    changed = bool(missing)
    user_policy_list = [member.policy.name for member in members]
    if changed and module.check_mode:
        user_policy_list += [policy.name for name, policy in missing]
    elif changed:
        for name, policy in missing:
            res = blade.post_object_store_access_policies_object_store_users(
                member_names=[username], policy_names=[name], **ctx
            )
            if res.status_code != 200:
                module.fail_json(
                    msg="Failed to add policy {0} to account user {1}. Error: {2}".format(
                        name, username, get_error_message(res)
                    )
                )
        user_policy_list = [
            member.policy.name
            for member in _user_policies(module, blade, username, ctx)
        ]
    module.exit_json(changed=changed, policy_list=user_policy_list)


def remove_policy(module, blade, user=None):
    """Remove a single or list of policies to an account user

    The array matches names without regard to case and returns them as they
    are stored. The user and each policy are addressed by the name the
    array returned for them. A policy that does not exist is not attached:
    it is left alone and the other policies of the task are removed.
    """
    ctx = _context_kwargs(module, get_rest_api_version(blade))
    username = module.params["account"] + "/" + module.params["name"]
    if isinstance(getattr(user, "name", None), str) and user.name:
        username = user.name
    wanted = _wanted_policies(module, blade, ctx, removing=True)
    members = _user_policies(module, blade, username, ctx)
    attached = set(member.policy.id for member in members)
    present = [(name, policy) for name, policy in wanted if policy.id in attached]
    changed = bool(present)
    if changed and module.check_mode:
        leaving = set(policy.id for name, policy in present)
        members = [member for member in members if member.policy.id not in leaving]
    elif changed:
        for name, policy in present:
            stored = policy.name if isinstance(policy.name, str) else name
            res = blade.delete_object_store_access_policies_object_store_users(
                member_names=[username], policy_names=[stored or name], **ctx
            )
            if res.status_code != 200:
                module.fail_json(
                    msg="Failed to remove policy {0} from account user {1}. Error: {2}".format(
                        name, username, get_error_message(res)
                    )
                )
        members = _user_policies(module, blade, username, ctx)
    module.exit_json(
        changed=changed, policy_list=[member.policy.name for member in members]
    )


def list_policy(module, blade):
    """List Object Store User Access Policies"""
    # Listing is read-only: it never changes the array, in or out of check mode.
    changed = False
    ctx = _context_kwargs(module, get_rest_api_version(blade))
    policy_list = []
    if module.params["account"] and module.params["name"]:
        username = module.params["account"] + "/" + module.params["name"]
        for user_policy in _user_policies(module, blade, username, ctx):
            policy_list.append(user_policy.policy.name)
    else:
        policies = blade.get_object_store_access_policies(**ctx)
        if policies.status_code != 200:
            module.fail_json(
                msg=context_not_in_fleet(policies, module.params["context"])
                or "Failed to get Object Store User Access Policies. "
                "Error: {0}".format(get_error_message(policies))
            )
        for policy in list(policies.items):
            policy_list.append(policy.name)
    module.exit_json(changed=changed, policy_list=policy_list)


def main():
    argument_spec = purefb_argument_spec()
    argument_spec.update(
        dict(
            state=dict(
                type="str", default="present", choices=["absent", "present", "show"]
            ),
            name=dict(type="str"),
            account=dict(type="str"),
            policy=dict(type="list", elements="str"),
            context=dict(type="str", default=""),
        )
    )
    required_if = [
        ["state", "present", ["name", "account", "policy"]],
        ["state", "absent", ["name", "account", "policy"]],
    ]
    module = AnsibleModule(
        argument_spec, required_if=required_if, supports_check_mode=True
    )

    state = module.params["state"]
    # No account and no user has a name that is empty or holds a comma, * or
    # a control character. For state=absent such a user has no policy to
    # remove, which is settled before the array is contacted. Any other
    # state is left to _single_names().
    absent_unless_one_object_name(module, _name_parts(module))
    if state == "absent":
        # the array ignores the blanks around a name; the name of the user
        # is put together from its parts
        for option in ("account", "name"):
            module.params[option] = module.params[option].strip()
        # likewise an entry of policy that names no policy has nothing to
        # remove; with none left the task is done
        given = module.params["policy"]
        module.params["policy"] = _policies_to_remove(module)
        if given and not module.params["policy"]:
            module.exit_json(changed=False)
    _single_names(module)
    blade = get_system(module)
    api_version = get_rest_api_version(blade)
    # An array without fleets carries out every request itself: a context
    # that names another array fails the task, whatever its state.
    fail_if_context_without_fleet(module, blade, api_version, CONTEXT_API_VERSION)
    if (
        LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
        and not module.params["context"]
    ):
        # If no context is provided set the context to the local array name
        fleet_res = blade.get_fleets()
        if fleet_res.status_code == 200 and list(fleet_res.items):
            module.params["context"] = _local_array_name(module, blade)

    # state=show without account/name lists every policy on the array, so the
    # user lookup (and its name concatenation) must only run when a user is named.
    user = None
    if module.params["account"] and module.params["name"]:
        username = module.params["account"] + "/" + module.params["name"]
        user = _get_user(module, blade, username, _context_kwargs(module, api_version))
        if user is None and state == "absent":
            # Nothing can be attached to a user that does not exist, so there
            # is nothing to remove: the same answer in check mode and in a run.
            _check_realm_is_shown(module, blade, username, api_version)
            module.exit_json(
                changed=False,
                policy_list=[],
                msg="Account User {0} does not exist, so it has no access "
                "policies to remove.".format(username),
            )
        if user is None:
            module.fail_json(msg="Account User {0} does not exist".format(username))
    if state == "show":
        list_policy(module, blade)
    elif state == "present":
        add_policy(module, blade, user)
    elif state == "absent":
        remove_policy(module, blade, user)

    module.exit_json(changed=False)


if __name__ == "__main__":
    main()
