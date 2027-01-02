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
module: purefb_certgrp
version_added: '1.4.0'
short_description: Manage FlashBlade Certifcate Groups
description:
- Manage certifcate groups for FlashBlades
- A certificate group lives at array level or in a realm. A group in a realm
  is named C(realm::group) and holds only certificates of that realm.
author:
- Everpure Ansible Team (@sdodsley) <pure-ansible-team@everpuredata.com>
options:
  state:
    description:
    - Create or delete certifcate group
    default: present
    type: str
    choices: [ absent, present ]
  name:
    description:
    - Name of the certificate group
    - A group that lives in a realm is named C(realm::group). The same name
      without the realm is a different group at array level.
    - A realm-scoped administrator must use the realm-qualified name; a bare
      name is not placed in, or resolved to, the administrator's realm.
    - A task manages one certificate group. A name with a C(*) or a comma,
      which the array reads as a pattern or as a list of names, is refused.
    - With I(state=absent) such a name, like an empty one, is the name of
      no certificate group. Nothing is removed and the task reports no
      change, with a warning. A task that removes reads one name with a comma
      before or after it, such as C(name,), as that name, as the array does.
    type: str
    required: true
  certificates:
    description:
    - List of certificates to add to the group (I(state=present)) or to
      remove from the group (I(state=absent)).
    - Certificates already in the group are left alone, so repeated runs
      report no change.
    - The array refuses to add a certificate that does not exist. Check
      mode reads each certificate to add and warns about one that does not
      exist.
    - When I(certificates) is not given, I(state=absent) deletes the whole
      group. A value of null, such as a variable that has no value, is read
      as not given.
    - An empty list names no certificate. No certificate is added or
      removed, and I(state=absent) keeps the group.
    - A group can only hold certificates of its own realm. Certificates in a
      realm are named C(realm::certificate), and a group at array level
      holds only certificates at array level. With I(state=present) a
      certificate from another scope is refused before anything is changed.
    - I(state=absent) removes the certificates that are in the group and
      reports no change for one that is not, a certificate from another
      scope included. An entry that is empty or holds a comma or a C(*) is
      the name of no certificate and is left out with a warning. An entry that
      is one name with a comma before or after it, such as C(name,), is that
      name.
    type: list
    elements: str
extends_documentation_fragment:
- everpure.flashblade.everpure.fb
"""

EXAMPLES = r"""
- name: Create a certifcate group
  everpure.flashblade.purefb_certgrp:
    name: test_grp
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6
- name: Create a certificate group and add existing certificates
  everpure.flashblade.purefb_certgrp:
    name: test_grp
    certificates:
      - cert1
      - cert2
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6
- name: Create a certificate group in realm realm1 with a certificate of that realm
  everpure.flashblade.purefb_certgrp:
    name: realm1::ca-group
    certificates:
      - realm1::ca1
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6
- name: Delete a certifcate from a group
  everpure.flashblade.purefb_certgrp:
    name: test_grp
    certificates:
      - cert2
    state: absent
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6
- name: Delete a certifcate group
  everpure.flashblade.purefb_certgrp:
    name: test_grp
    state: absent
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6
"""

RETURN = r"""
"""

from ansible.module_utils.basic import AnsibleModule
from ansible_collections.everpure.flashblade.plugins.module_utils.purefb import (
    get_system,
    purefb_argument_spec,
)
from ansible_collections.everpure.flashblade.plugins.module_utils.common import (
    absent_unless_one_object_name,
    drop_unless_one_object_name,
    get_error_message,
    get_rest_api_version,
    same_object_name,
)
from ansible_collections.everpure.flashblade.plugins.module_utils.version import (
    LooseVersion,
)

# Realms arrived with REST 2.19; an older array has no realm to read.
REALM_API_VERSION = "2.19"


def _realm_of(name):
    """Return the realm of a realm::name name, empty for an array-level name."""
    return name.rpartition("::")[0]


def _names(value):
    """Return the names in value the way the array reads them.

    The array takes a comma for a separator between names and ignores white
    space around a name, so "a, b" names a and b, whether it arrives as two
    entries of a list or as one. An empty name names nothing and is left
    out. Certificate names are compared, and sent, in this form.
    """
    if not isinstance(value, list):
        value = [value]
    names = []
    for entry in value:
        for name in str(entry or "").split(","):
            if name.strip():
                names.append(name.strip())
    return names


def _absent_unless_one_group(module):
    """End a removing task for a certificate group that no group can be.

    No certificate group and no realm has a name that is empty or that
    holds a comma, a * or a control character, so a group of such a name
    does not exist: there is no group to delete and no member to remove.
    The same holds for the realm and for the group of a name given as
    realm::group: the name as a whole can pass although one of the two is
    empty. Nothing is read for this, so the task ends with a warning before
    the array is contacted, in check mode too. A task that does not remove
    is left to _check_name().
    """
    absent_unless_one_object_name(module, ["name"])
    realm, separator, group = module.params["name"].rpartition("::")
    if separator:
        absent_unless_one_object_name(
            module, {"realm of name": realm, "group of name": group}
        )


def _certificates_to_remove(module):
    """Settle which certificates a removing task names.

    An entry that no certificate can have as its name, an empty one or one
    with a comma or a *, names no member of the group: it is left out with
    a warning and the other entries are removed. A task that listed
    certificates and is left with none removes nothing, so it ends here,
    before the array is contacted. A certificate of another realm than the
    group is a name like any other: it is no member of the group, so there
    is nothing to remove for it. An empty list, and a task without
    certificates, is left as it was given.
    """
    if module.params["state"] != "absent":
        return
    given = module.params["certificates"]
    certificates = drop_unless_one_object_name(module, "certificates")
    if given and not certificates:
        module.exit_json(changed=False)
    module.params["certificates"] = certificates


def _check_name(module):
    """Fail when name is a list of certificate group names or a pattern.

    The array reads a comma as the separator of a list of names and a * as
    a pattern, so such a name addresses every group of the list, or every
    group the pattern matches, while a task reads, compares and reports
    one group. It is refused before the array is asked, in check mode too.
    """
    name = module.params["name"]
    if "," in name:
        module.fail_json(
            msg="Certificate group {0} is a list of names: a comma separates "
            "names, and a task manages one certificate group.".format(name)
        )
    if "*" in name:
        module.fail_json(
            msg="Certificate group {0} is a pattern: the array reads * as any "
            "characters, and a task manages one certificate group.".format(name)
        )


def _check_certificate_realms(module):
    """Fail when certificates names a certificate the group cannot hold.

    A group in a realm holds only certificates of that realm and a group at
    array level only certificates at array level. The array refuses any
    other certificate when it is added, which check mode cannot foresee, so
    it is settled here, before anything is read or written. The array
    matches names without regard to case, so the realms are compared that
    way. A task that removes certificates is not judged: a certificate of
    another scope is no member of the group, so nothing is removed for it.
    """
    # the array ignores white space around a name
    group = module.params["name"].strip()
    if not group:
        # no group is named: that is the array's to answer
        return
    realm = _realm_of(group)
    for certificate in _names(module.params["certificates"]):
        if _realm_of(certificate).lower() == realm.lower():
            continue
        if realm:
            module.fail_json(
                msg=(
                    "Certificate {0} is not in realm {1}. Certificate group "
                    "{2} can only hold certificates of its own realm, named "
                    "{1}::<certificate>."
                ).format(certificate, realm, group)
            )
        module.fail_json(
            msg=(
                "Certificate {0} is in a realm. Certificate group {1} is not "
                "in a realm and can only hold certificates that are not in "
                "one either."
            ).format(certificate, group)
        )


def _check_realm(module, blade):
    """Fail a check mode run that would create a group in an unusable realm.

    The array refuses to create a group in a realm that does not exist, has
    been destroyed or is not open to the caller. A real run gets that answer
    from the create itself; check mode sends nothing, so it reads the realm
    instead of reporting a change the real run cannot make. A realm the
    caller has no access to is read as an empty list and its create is
    refused with "Realm does not exist.". Only a definite answer fails the
    task.
    """
    name = module.params["name"]
    # the array ignores white space around a name
    realm = _realm_of(name.strip())
    if not realm or LooseVersion(REALM_API_VERSION) > LooseVersion(
        get_rest_api_version(blade)
    ):
        return
    res = blade.get_realms(names=[realm])
    if res.status_code == 200:
        items = list(res.items)
        if not items:
            error = "Realm does not exist."
        elif getattr(items[0], "destroyed", False) is True:
            error = "Realm has been destroyed."
        else:
            return
    else:
        error = get_error_message(res)
        if "does not exist" not in str(error).lower():
            return
    module.fail_json(
        msg="Failed to create certificate group {0}. Error: {1}".format(name, error)
    )


def _check_certificates(module, blade, certificates):
    """Warn in check mode about a certificate that would be added and that
    the array does not have.

    The array refuses to add a certificate that does not exist. A real run
    gets that answer from the request that adds it; check mode sends
    nothing, so it reads each certificate. A certificate that is missing
    can be one that an earlier task of the play creates, which check mode
    did not create either, so the task goes on and reports the change with
    a warning. The members of the certificate groups are read by the name
    of the certificate: like the request that adds a member, that read
    takes the name as it is and not as a pattern, and it answers a
    certificate the array does not have with "Certificate does not exist.".
    A read that the array refuses for another reason says nothing about
    the certificate; the warning gives the answer of the array.
    """
    group = module.params["name"]
    for certificate in certificates:
        res = blade.get_certificate_groups_certificates(certificate_names=[certificate])
        if res.status_code == 200:
            continue
        error = get_error_message(res)
        if "does not exist" in str(error).lower():
            module.warn(
                "Certificate {0}, which would be added to certificate group "
                "{1}, does not exist. A real run fails unless the certificate "
                "is created first.".format(certificate, group)
            )
        else:
            module.warn(
                "Certificate {0}, which would be added to certificate group "
                "{1}, could not be read. Error: {2}".format(certificate, group, error)
            )


def _group_exists(module, blade):
    """Return True when the certificate group exists.

    A missing group is itself a 400 here ("Certificate group does not
    exist."), so only that answer reads as absent. Any other failure fails
    the task rather than passing for "absent", which would let state=absent
    report no change, or state=present attempt a create, on an error.

    The array finds a group without regard to letter case and to white
    space around the name. A removing task goes on with the name as the
    array stores it, so that it removes the group the read returned. A
    name the array returns in any other form is not taken over.
    """
    res = blade.get_certificate_groups(names=[module.params["name"]])
    if res.status_code == 200:
        if module.params["state"] == "absent":
            stored = getattr(next(iter(res.items), None), "name", None)
            if isinstance(stored, str) and same_object_name(
                stored, module.params["name"]
            ):
                module.params["name"] = stored
        return True
    error = get_error_message(res)
    if "does not exist" not in str(error).lower():
        module.fail_json(
            msg="Failed to read certificate group {0}. Error: {1}".format(
                module.params["name"], error
            )
        )
    return False


def delete_certgrp(module, blade):
    """Delete certificate group"""
    changed = True
    if not module.check_mode:
        res = blade.delete_certificate_groups(names=[module.params["name"]])
        if res.status_code != 200:
            module.fail_json(
                msg="Failed to delete certificate group {0}. Error: {1}".format(
                    module.params["name"], get_error_message(res)
                )
            )
    module.exit_json(changed=changed)


def create_certgrp(module, blade):
    """Create certificate group"""
    changed = True
    if module.check_mode:
        _check_realm(module, blade)
        _check_certificates(module, blade, _names(module.params["certificates"]))
    else:
        res = blade.post_certificate_groups(names=[module.params["name"]])
        if res.status_code != 200:
            module.fail_json(
                msg="Failed to create certificate group {0}. Error: {1}".format(
                    module.params["name"], get_error_message(res)
                )
            )
        certificates = _names(module.params["certificates"])
        if certificates:
            res = blade.post_certificate_groups_certificates(
                certificate_names=certificates,
                certificate_group_names=[module.params["name"]],
            )
            if res.status_code != 200:
                blade.delete_certificate_groups(names=[module.params["name"]])
                module.fail_json(
                    msg="Failed to add certificates {0}. Error: {1}".format(
                        certificates, get_error_message(res)
                    )
                )
    module.exit_json(changed=changed)


def get_group_certificates(module, blade):
    """Return the names of the certificates currently in the group"""
    res = blade.get_certificate_groups_certificates(
        certificate_group_names=[module.params["name"]]
    )
    if res.status_code != 200:
        module.fail_json(
            msg="Failed to get certificate list for group {0}. Error: {1}".format(
                module.params["name"], get_error_message(res)
            )
        )
    return [item.member.name for item in list(res.items)]


def update_certgrp(module, blade):
    """Add certificates to, or remove certificates from, an existing group"""
    changed = False
    current = get_group_certificates(module, blade)
    # The array matches names without regard to case and returns the stored
    # spelling, so members are compared lower-cased and removed by the name
    # the array reports.
    wanted = _names(module.params["certificates"])
    members = [cert.lower() for cert in current]
    if module.params["state"] == "present":
        to_add = [cert for cert in wanted if cert.lower() not in members]
        if to_add:
            changed = True
            if module.check_mode:
                _check_certificates(module, blade, to_add)
            else:
                res = blade.post_certificate_groups_certificates(
                    certificate_names=to_add,
                    certificate_group_names=[module.params["name"]],
                )
                if res.status_code != 200:
                    module.fail_json(
                        msg="Failed to add certificates {0} to group {1}. Error: {2}".format(
                            to_add, module.params["name"], get_error_message(res)
                        )
                    )
    else:
        unwanted = [cert.lower() for cert in wanted]
        to_remove = [cert for cert in current if cert.lower() in unwanted]
        if to_remove:
            changed = True
            if not module.check_mode:
                res = blade.delete_certificate_groups_certificates(
                    certificate_names=to_remove,
                    certificate_group_names=[module.params["name"]],
                )
                if res.status_code != 200:
                    module.fail_json(
                        msg="Failed to delete certificates {0} from group {1}. Error: {2}".format(
                            to_remove, module.params["name"], get_error_message(res)
                        )
                    )
    module.exit_json(changed=changed)


def main():
    argument_spec = purefb_argument_spec()
    argument_spec.update(
        dict(
            state=dict(type="str", default="present", choices=["absent", "present"]),
            name=dict(type="str", required=True),
            certificates=dict(type="list", elements="str"),
        )
    )

    module = AnsibleModule(argument_spec, supports_check_mode=True)

    state = module.params["state"]
    # A removing task for a name that no certificate group can have, or
    # that lists only names that no certificate can have, has nothing to
    # remove. That is settled before the array is contacted.
    _absent_unless_one_group(module)
    _certificates_to_remove(module)
    _check_name(module)
    if state == "present":
        _check_certificate_realms(module)
    blade = get_system(module)

    certgrp = _group_exists(module, blade)

    if certgrp and state == "present" and module.params["certificates"]:
        update_certgrp(module, blade)
    elif state == "present" and not certgrp:
        create_certgrp(module, blade)
    elif state == "absent" and certgrp:
        # Only a task without certificates deletes the group. A list that
        # names no certificate, such as an empty one, removes nothing.
        if module.params["certificates"] is None:
            delete_certgrp(module, blade)
        else:
            update_certgrp(module, blade)

    module.exit_json(changed=False)


if __name__ == "__main__":
    main()
