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

DOCUMENTATION = r"""
---
module: purefb_remote_cred
version_added: '1.0.0'
short_description: Create, modify and delete FlashBlade object store remote credentials
description:
- Create, modify and delete object store remote credentials
- You must have a correctly configured remote array or target
- The secret access key cannot be read back from the array, so an existing
  credential is only updated when I(access_key) differs from the configured
  access key ID, or when I(force) is set.
- A remote credential belongs to a realm when I(name) is given as
  C(realm::name). The realm prefix goes on I(name) only. I(target) is an
  array-level object and its name never carries a realm prefix.
- A remote credential in a realm needs an S3 target that is shared with the
  realm, see M(everpure.flashblade.purefb_resource_access).
- A realm-scoped administrator must use the realm-qualified name; a bare
  name is not placed in, or resolved to, the administrator's realm.
- With I(state=absent) a I(target) that does not exist is not a failure. A
  target that does not exist has no credential to delete, so the task
  reports no change and returns a message that names the target.
author:
- Everpure Ansible Team (@sdodsley) <pure-ansible-team@everpuredata.com>
options:
  state:
    description:
    - Define state of remote credential
    - With C(absent), a credential that does not exist is no change. That
      includes the credential of a I(target) that does not exist. When the
      array answers that it has no array connection and no target of that
      name, and no such credential, the task reports no change and the
      returned message names the target.
    - The array gives a realm-scoped administrator that same answer for a
      target that is not shared with its realm, and for a connected array
      that is given by its management address. The module cannot tell these
      from a target that does not exist, so it reports no change for them as
      well. Nothing is deleted.
    - The array also answers that a credential does not exist when the
      credential is in a realm that the identity of the task is not shown.
      When I(name) names a realm, C(absent) reads that realm before it
      reports no change. The task fails when the realm is not shown to the
      identity of the task, because the credential may then exist. A realm
      that does not exist has no credential, which is no change.
    - For a I(name) without a realm the module cannot tell a credential
      that a realm-scoped administrator is not shown from one that does
      not exist, so the task reports no change.
    - With C(present) a I(target) that exists but is not connected fails the
      task. With C(absent) the credential of such a target is deleted when
      the array shows it, and the task reports no change when it does not.
    - A I(name) or I(target) that is empty or holds a comma or C(*) is the
      name of no credential and of no target. With C(absent) there is
      nothing to delete, so the task reports no change with a warning. With
      C(present) the task fails.
    default: present
    choices: [ absent, present ]
    type: str
  name:
    description:
    - The name of the credential, without the name of its target.
    - For a credential in a realm use C(realm::name). The same name without
      the realm prefix is a different credential, at the array level.
    - A task manages one credential. A name that holds a comma or C(*) is
      refused with I(state=present), because the array reads a comma as the
      separator of a list of names and C(*) as a pattern. With
      I(state=absent) see I(state).
    required: true
    type: str
  access_key:
    description:
    - Access Key ID of the S3 target
    type: str
  secret:
    description:
    - Secret Access Key for the S3 or Azure target
    type: str
  target:
    description:
    - Name of the connected remote array, or of the S3 target, that the
      credential is for.
    - A connected remote array can also be given by its management address.
    - The name is not case sensitive and never carries a realm prefix.
    - For a credential in a realm use an S3 target that is shared with the
      realm, see M(everpure.flashblade.purefb_resource_access) with
      I(resource_type=targets) and I(scope_type=realms). The array refuses
      the credential until the target is shared, which check mode cannot
      foresee.
    - Purity//FB 4.8.8 and 4.8.9 do not create a remote credential in a
      realm for a connected array. On an array that has realms (REST API
      2.19 or later) a task with I(state=present) for a credential named
      C(realm::name) that does not exist yet, with a connected array as
      I(target), given by name or by management address, therefore fails
      before anything is sent, in check mode as well.
    - A realm-scoped administrator sees only the S3 targets that are shared
      with its realm. An administrator whose realm has a realm connection is
      shown the connected array as well, without its addresses.
    - A remote realm cannot be given as the target.
    required: true
    type: str
  force:
    description:
    - Re-send I(access_key) and I(secret) to an existing credential even
      when the access key ID is unchanged.
    - Required to rotate the secret of a credential whose access key ID
      stays the same, because the array never returns the current secret.
    - Always reports a change when set.
    type: bool
    default: false
    version_added: "1.29.0"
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

EXAMPLES = r"""
- name: Create remote credential
  everpure.flashblade.purefb_remote_cred:
    name: cred1
    access_key: "3794fb12c6204e19195f"
    secret: "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"
    target: target1
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Create remote credential in realm realm1 for an S3 target shared with the realm
  everpure.flashblade.purefb_remote_cred:
    name: realm1::cred1
    access_key: "3794fb12c6204e19195f"
    secret: "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"
    target: target1
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Delete remote credential
  everpure.flashblade.purefb_remote_cred:
    name: cred1
    target: target1
    state: absent
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641
"""

RETURN = r"""
"""

HAS_PYPURECLIENT = True
try:
    from pypureclient.flashblade import (
        ObjectStoreRemoteCredentialsPost,
        ObjectStoreRemoteCredentials,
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
    fail_if_realm_is_not_shown,
    get_error_message,
    get_rest_api_version,
    local_array_name,
    one_object_name,
)

CONTEXT_API_VERSION = "2.17"
# Realms arrived with REST 2.19; an older array has no credential in a realm.
REALM_API_VERSION = "2.19"
CONNECTED = ("connected", "connecting", "partially_connected")


def _realm_of(name):
    """Return the realm of a realm::name name, empty for an array-level name"""
    return name.rpartition("::")[0].strip()


def _same_name(first, second):
    """Return True when the array reads both names as the same name

    The array matches names without regard to case. A name the array did
    not return is the same as no name.
    """
    return (first or "").lower() == (second or "").lower()


def _check_name(module):
    """Refuse a name the array reads as a list of names or as a pattern

    In a read the array takes a comma for the separator of a list of names
    and * for a pattern, so such a name answers with several credentials, of
    this target or of another one, and the first of them would be taken for
    the credential of the task. A credential is created and changed one name
    at a time, so the name is refused before the array is asked. A task that
    deletes does not come here, see _names_of_removal().
    """
    name = module.params["name"]
    if "," in name or "*" in name:
        module.fail_json(
            msg="Remote credential name {0} is not the name of one credential: "
            "the array reads a comma as the separator of a list of names and "
            "* as a pattern.".format(name)
        )


def _names_of_removal(module):
    """End state absent with no change for a name no object can have

    No credential and no target has a name that is empty or that the array
    reads as a list of names or as a pattern, so there is nothing to delete:
    the task ends unchanged with a warning, before the array is asked. The
    parts of a realm::name name are looked at one by one.

    Otherwise the task goes on with the names without the blanks around
    them, which the array ignores.
    """
    realm, separator, name = module.params["name"].rpartition("::")
    parts = {"name": name}
    if separator:
        parts = {"realm of name": realm, "name": name}
    parts["target"] = module.params["target"]
    absent_unless_one_object_name(module, parts)
    name = one_object_name(name)
    if separator:
        name = one_object_name(realm) + separator + name
    module.params["name"] = name
    module.params["target"] = one_object_name(module.params["target"])


def _fail_read(module, res, what):
    """Fail the task with the array's answer to a read

    A read that is refused because the array named in context is not in
    the fleet says so.
    """
    module.fail_json(
        msg=context_not_in_fleet(res, module.params["context"])
        or "Failed to get {0}. Error: {1}".format(what, get_error_message(res))
    )


def _items(module, res, what, absent_ok=False):
    """Return the items a read answered with

    A read that does not answer 200 fails the task with the array's
    message, so a refusal is never a traceback and never mistaken for a
    missing object. With absent_ok the array's "does not exist" is an empty
    list: only that answer means absent.
    """
    if res.status_code == 200:
        return list(res.items)
    error = get_error_message(res)
    if not (absent_ok and "does not exist" in str(error).lower()):
        _fail_read(module, res, what)
    return []


def _context_kwargs(module, blade, api_version=None):
    """Return the fleet context of the task as keyword arguments of a read

    The REST version is read from the array unless the caller has it.
    """
    if api_version is None:
        api_version = get_rest_api_version(blade)
    if (
        LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
        and module.params["context"]
    ):
        return {"context_names": [module.params["context"]]}
    return {}


def _does_not_exist(module, res, what):
    """Return True when the array answered a read by name with "does not exist"

    An answer of 200 is not that answer, with or without items: the array
    answers a realm-scoped administrator 200 and no item for an array
    connection that it has but does not show. Any other error fails the task
    with the array's message.
    """
    if res.status_code == 200:
        return False
    error = get_error_message(res)
    if "does not exist" not in str(error).lower():
        _fail_read(module, res, what)
    return True


def _check_realm_is_shown(module, blade, api_version):
    """Fail when the realm of the credential is not shown to the identity of
    the task

    Called for state absent once the array has answered that the credential
    does not exist. The array gives that answer for every credential of a
    realm outside the scope of the identity as well, and lists such a realm
    as nothing: the credential may then exist, so the task cannot report
    that there is nothing to delete. A realm that is shown, or that does not
    exist, has no such credential. A name without a realm has no realm to
    read, and the task is not failed here.

    The read of the realm is the one request this adds: the REST version
    is the one main() has read.
    """
    name = module.params["name"]
    fail_if_realm_is_not_shown(
        module,
        blade,
        name.partition("::")[0].strip() if "::" in name else "",
        "Remote credential {0}/{1}".format(module.params["target"], name),
        api_version,
        _context_kwargs(module, blade, api_version),
    )


def _exit_when_target_is_missing(module, blade, api_version):
    """End state absent with no change when the array has no such target

    The array is asked for the target by name, as an array connection and as
    a target, and then for the credential itself. Only when it answers "does
    not exist" to all three is there nothing to delete: the task ends
    unchanged with a message that names the target. With any other answer
    this returns and the task fails as it does for state present, so a
    credential that the array shows is never reported as absent.

    The target is the name of one target here: a task with another name
    has ended before, see _names_of_removal().

    The array gives a realm-scoped administrator the same three answers for
    a target that is not shared with its realm, and for a connected array
    given by its management address, as for a target that does not exist.
    The module cannot tell these apart; the state option says so. It gives
    the answer for the credential also for one in a realm the identity of
    the task is not shown, which _check_realm_is_shown() rules out.
    """
    target = module.params["target"]
    kwargs = _context_kwargs(module, blade)
    if not _does_not_exist(
        module,
        blade.get_array_connections(remote_names=[target], **kwargs),
        "array connection {0}".format(target),
    ):
        return
    if not _does_not_exist(
        module,
        blade.get_targets(names=[target], **kwargs),
        "target {0}".format(target),
    ):
        return
    if get_remote_cred(module, blade):
        return
    _check_realm_is_shown(module, blade, api_version)
    msg = "Target {0} does not exist, so it has no remote credential {1}.".format(
        target, module.params["name"]
    )
    if "::" in target:
        msg += (
            " The name of a target has no realm prefix: for a remote credential"
            " in a realm give name as realm::name."
        )
    module.exit_json(changed=False, msg=msg)


def _fail_not_connected(module):
    """Fail for a target that is not among the connected arrays and targets"""
    target = module.params["target"]
    msg = (
        "Selected target {0} is not connected, or is not visible to "
        "this user.".format(target)
    )
    if "::" in target:
        msg += (
            " The name of a target has no realm prefix: for a remote credential"
            " in a realm give name as realm::name."
        )
    elif _realm_of(module.params["name"]):
        msg += (
            " A remote credential in a realm needs an S3 target that is shared"
            " with the realm."
        )
    module.fail_json(msg=msg)


def _fail_realm_on_array_connection(module):
    """Fail for a new credential in a realm whose target is a connected array

    The array creates a remote credential in a realm for an S3 target that
    is shared with the realm and refuses one for an array connection, as
    seen on Purity//FB 4.8.8 and 4.8.9. The names of the task decide that
    once the target is resolved, so the task fails before the check-mode
    exit and before anything is sent. Not called for an array without
    realms, which is left to answer such a name itself.
    """
    module.fail_json(
        msg="Remote credential {0} is in a realm and target {1} is a connected "
        "array: the array does not create a remote credential in a realm for "
        "an array connection. A remote credential in a realm needs an S3 "
        "target that is shared with the realm.".format(
            module.params["name"], module.params["target"]
        )
    )


def get_connected(module, blade):
    """Return the name of the array or target, whether it is connected, and
    whether it is a connected array

    The name the array stores is returned, so that a target given in another
    letter case, or a connected array given by its management address, is
    addressed by its own name. When nothing connected matches, the second
    value is False and the name is that of the array connection or target
    that matches in another state, or None when none does. A credential is
    created and changed for a connected target only; a credential that the
    array holds for one in another state can still be deleted. The third
    value is True when the connected match is an array connection, and
    False for an S3 target and when nothing connected matches.
    """
    found = None
    api_version = get_rest_api_version(blade)
    if (
        LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
        and module.params["context"]
    ):
        connected_blades = blade.get_array_connections(
            context_names=[module.params["context"]]
        )
    else:
        connected_blades = blade.get_array_connections()
    for target in _items(module, connected_blades, "array connections"):
        remote = getattr(getattr(target, "remote", None), "name", None)
        if remote and (
            _same_name(remote, module.params["target"])
            or target.management_address == module.params["target"]
        ):
            if target.status in CONNECTED:
                return remote, True, True
            found = found or remote
    if (
        LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
        and module.params["context"]
    ):
        connected_targets = blade.get_targets(context_names=[module.params["context"]])
    else:
        connected_targets = blade.get_targets()
    for target in _items(module, connected_targets, "targets"):
        if _same_name(target.name, module.params["target"]):
            if target.status in CONNECTED:
                return target.name, True, False
            found = found or target.name
    return found, False, False


def get_remote_cred(module, blade):
    """Return Remote Credential or None"""
    api_version = get_rest_api_version(blade)
    if (
        LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
        and module.params["context"]
    ):
        res = blade.get_object_store_remote_credentials(
            names=[module.params["target"] + "/" + module.params["name"]],
            context_names=[module.params["context"]],
        )
    else:
        res = blade.get_object_store_remote_credentials(
            names=[module.params["target"] + "/" + module.params["name"]]
        )
    items = _items(
        module,
        res,
        "remote credential {0}/{1}".format(
            module.params["target"], module.params["name"]
        ),
        absent_ok=True,
    )
    return items[0] if items else None


def create_credential(module, blade):
    """Create remote credential"""
    changed = True
    api_version = get_rest_api_version(blade)
    if not module.check_mode:
        remote_cred = module.params["target"] + "/" + module.params["name"]
        remote_credentials = ObjectStoreRemoteCredentialsPost(
            access_key_id=module.params["access_key"],
            secret_access_key=module.params["secret"],
        )
        if (
            LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
            and module.params["context"]
        ):
            res = blade.post_object_store_remote_credentials(
                names=[remote_cred],
                remote_credentials=remote_credentials,
                context_names=[module.params["context"]],
            )
        else:
            res = blade.post_object_store_remote_credentials(
                names=[remote_cred], remote_credentials=remote_credentials
            )
        if res.status_code != 200:
            module.fail_json(
                msg="Failed to create remote credential {0}. Error: {1}".format(
                    remote_cred, get_error_message(res)
                )
            )
    module.exit_json(changed=changed)


def update_credential(module, blade, current_cred):
    """Update remote credential

    The secret cannot be read back, so a change is only detected through
    the access key ID unless the caller forces a re-send.
    """
    changed = False
    api_version = get_rest_api_version(blade)
    if (
        module.params["force"]
        or getattr(current_cred, "access_key_id", None) != module.params["access_key"]
    ):
        changed = True
    if changed and not module.check_mode:
        remote_cred = module.params["target"] + "/" + module.params["name"]
        new_attr = ObjectStoreRemoteCredentials(
            access_key_id=module.params["access_key"],
            secret_access_key=module.params["secret"],
        )
        if (
            LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
            and module.params["context"]
        ):
            res = blade.patch_object_store_remote_credentials(
                names=[remote_cred],
                remote_credentials=new_attr,
                context_names=[module.params["context"]],
            )
        else:
            res = blade.patch_object_store_remote_credentials(
                names=[remote_cred], remote_credentials=new_attr
            )
        if res.status_code != 200:
            module.fail_json(
                msg="Failed to update remote credential {0}. Error: {1}".format(
                    remote_cred, get_error_message(res)
                )
            )
    module.exit_json(changed=changed)


def delete_credential(module, blade, current_cred):
    """Delete remote credential, under the name the array stores for it"""
    changed = True
    api_version = get_rest_api_version(blade)
    if not module.check_mode:
        remote_cred = getattr(current_cred, "name", None) or (
            module.params["target"] + "/" + module.params["name"]
        )
        if (
            LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
            and module.params["context"]
        ):
            res = blade.delete_object_store_remote_credentials(
                names=[remote_cred], context_names=[module.params["context"]]
            )
        else:
            res = blade.delete_object_store_remote_credentials(names=[remote_cred])
        if res.status_code != 200:
            module.fail_json(
                msg="Failed to delete remote credential {0}. Error: {1}".format(
                    remote_cred, get_error_message(res)
                )
            )
    module.exit_json(changed=changed)


def main():
    argument_spec = purefb_argument_spec()
    argument_spec.update(
        dict(
            state=dict(type="str", default="present", choices=["present", "absent"]),
            name=dict(type="str", required=True),
            access_key=dict(type="str", no_log=False),
            secret=dict(type="str", no_log=True),
            target=dict(type="str", required=True),
            force=dict(type="bool", default=False),
            context=dict(type="str", default=""),
        )
    )

    required_if = [["state", "present", ["access_key", "secret"]]]

    module = AnsibleModule(
        argument_spec, required_if=required_if, supports_check_mode=True
    )

    if not HAS_PYPURECLIENT:
        module.fail_json(msg="py-pure-client sdk is required for this module")

    state = module.params["state"]
    if state == "absent":
        _names_of_removal(module)
    else:
        _check_name(module)
    blade = get_system(module)
    api_version = get_rest_api_version(blade)
    if (
        LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
        and not module.params["context"]
    ):
        # If no context is provided set the context to the local array name
        fleet_res = blade.get_fleets()
        if fleet_res.status_code == 200 and list(fleet_res.items):
            module.params["context"] = local_array_name(module, blade)
    target, connected, array_connection = get_connected(module, blade)

    if not connected:
        if state == "present":
            _fail_not_connected(module)
        if not target:
            _exit_when_target_is_missing(module, blade, api_version)
            _fail_not_connected(module)
        # state absent goes on for a target that exists in another state:
        # a credential the array shows for it is deleted, none is no change
    # The credential is addressed by the name the array stores for its target
    module.params["target"] = target

    remote_cred = get_remote_cred(module, blade)

    if state == "present" and not remote_cred:
        if (
            array_connection
            and _realm_of(module.params["name"])
            and LooseVersion(REALM_API_VERSION) <= LooseVersion(api_version)
        ):
            _fail_realm_on_array_connection(module)
        create_credential(module, blade)
    elif state == "present":
        update_credential(module, blade, remote_cred)
    elif state == "absent" and remote_cred:
        delete_credential(module, blade, remote_cred)
    elif state == "absent":
        # The array answers "does not exist" also for a credential of a
        # realm the identity of the task is not shown, so that is ruled out
        # before the credential is taken as absent.
        _check_realm_is_shown(module, blade, api_version)

    module.exit_json(changed=False)


if __name__ == "__main__":
    main()
