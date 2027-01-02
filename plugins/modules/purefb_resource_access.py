#!/usr/bin/python
# -*- coding: utf-8 -*-

# Copyright: (c) 2026, Simon Dodsley (simon@everpuredata.com)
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
module: purefb_resource_access
version_added: '1.28.0'
short_description: Manage Resource Access on Everpure FlashBlades
description:
    - Create or delete resource access on Everpure FlashBlades.
    - A resource access shares an array-level resource with a realm, so that
      the objects of the realm can use it. The resource stays at the array
      level.
    - A shared DNS configuration can also be changed from the realm. On
      Purity//FB 4.8 an administrator whose management access is limited to
      a realm can change a DNS configuration that is shared with that realm,
      for example its nameservers, and a configuration shared with several
      realms can be changed by the administrators of each of them. Share a
      DNS configuration that serves only the realms it is shared with.
author:
    - Everpure Ansible Team (@sdodsley) <pure-ansible-team@everpuredata.com>
    - Leo Wahlandt (@valen98) <wahlandtleo@gmail.com>
options:
  resource_type:
    description:
      - The type of resource you want to add, given as the REST collection
        name of the resource.
      - The set of valid resource types is defined by the array and grows
        with the REST API version, so it is not validated by this module.
      - For a realm scope, the array accepts the array-level resources that
        can be shared with a realm. Purity//FB 4.6 accepts C(subnets) and
        C(dns). Purity//FB 4.8 accepts C(subnets), C(dns), C(targets) (a
        remote S3 target managed with
        M(everpure.flashblade.purefb_target)), C(sso/oidc/idps) (an OIDC
        identity provider managed with M(everpure.flashblade.purefb_oidc))
        and C(sso/saml2/idps) (a SAML2 identity provider managed with
        M(everpure.flashblade.purefb_saml)).
      - Purity//FB 4.8 keeps OIDC identity providers at the array level. A
        provider has to be shared with a realm before the trust policies of
        the object store roles in that realm can name it, and the array
        refuses to revoke the share while one of them does.
      - Policies cannot be shared with a realm through a resource access;
        the array rejects them with C(Invalid resource type). A policy for
        a realm, for example an NFS export policy, is created in the realm
        under the name C(realm::policy).
    type: str
    required: true
  resource_name:
    description:
      - The name of the resource you want to target.
      - An array-level resource is shared under its own name, without a
        realm prefix. Purity//FB 4.8 does not find an OIDC identity provider
        under the name C(realm::provider).
      - Names are unique on the array whatever their case, and an existing
        resource access is found whatever the case of I(resource_name) and
        I(scope_name). To create one, give both names as the array holds
        them. Purity//FB 4.8 does not find a realm, a subnet, a DNS
        configuration, a target or an OIDC identity provider under a name
        in another case when a resource access is created.
      - This is the name of one resource. For the resource types named
        under I(resource_type) a name with a comma, which the array reads
        as a separator of names, is refused with I(state=present). With
        I(state=absent) no resource access is held under such a name and
        the task reports no change.
      - With I(state=absent) a I(resource_name) or I(scope_name) that is
        empty or holds a comma, a C(*) or a control character is not the
        name of one object. The task reports no change, with a warning,
        and revokes nothing. A task that removes reads one name with a comma
        before or after it, such as C(name,), as that name, as the array does.
    type: str
    required: true
  state:
    description:
      - Define whether the resource access should exist or not.
      - With C(absent) a resource access that the array does not hold
        reports no change, whatever the names and types of the task hold,
        and also on a Purity//FB version without resource accesses.
    type: str
    default: present
    choices: [ absent, present ]
  scope_type:
    description:
      - The type of scopes.
      - When using Realms, this value will be 'realms'
      - As with I(resource_type), the set of valid scope types is defined
        by the array and is not validated by this module.
    type: str
    required: true
  scope_name:
    description:
      - The name of the scope, that should be using the resource.
      - For a realm scope, the name of the realm as the array holds it. A
        realm name with a comma, which the array reads as a separator of
        names, is refused, and so is a realm name with a C(*), which the
        array reads as a pattern. A C(*) is refused whatever the letter
        case of I(scope_type), because an existing resource access is
        found under any letter case of it.
      - These names are refused with I(state=present). With I(state=absent)
        no resource access is held under such a name, so the task reports
        no change and revokes nothing. It gives a warning, see
        I(resource_name). A task that removes reads one name with a comma
        before or after it, such as C(name,), as that name, as the array does.
      - You can not rename a resource access.
      - Resource access are immutable. You have to delete it and then create a new one.
    type: str
    required: true
notes:
- Check mode sends no request that changes the array. For a new resource
  access with a realm scope it reads the realm and, for the resource types
  named under I(resource_type), the resource, and fails as the create
  request would when the array does not hold one of them under the name
  given. What these reads do not settle is reported with a warning and the
  change is predicted, because only the array decides it. This applies to a
  resource type or scope type other than the ones named here, a destroyed
  realm, a resource that belongs to a realm, a read the array refuses and a
  read that does not return the name given.
- Whether the array accepts a revoke is only known when the request is
  sent, and so is whether an administrator who may read the resource
  accesses may also change them.
- The array refuses to destroy a realm while a resource access names it.
  Revoke the resource accesses of a realm before the realm is destroyed
  with M(everpure.flashblade.purefb_realm).
- The module reads the resource accesses to find out whether one exists.
  Purity//FB 4.8 refuses that read with C(Operation not permitted) for an
  administrator whose management access is limited to a realm. With
  I(state=absent) and in check mode the module then fails with the error of
  the array; with I(state=present) it still sends the create request, which
  Purity//FB 4.8 refuses for such an administrator as well.
extends_documentation_fragment:
- everpure.flashblade.everpure.fb
"""

EXAMPLES = r"""
- name: Delegate subnet subnet_foo to realm realm_foo
  everpure.flashblade.purefb_resource_access:
    resource_type: subnets
    resource_name: subnet_foo
    scope_type: realms
    scope_name: realm_foo
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6

- name: Share the data DNS configuration dns_foo with realm realm_foo
  everpure.flashblade.purefb_resource_access:
    resource_type: dns
    resource_name: dns_foo
    scope_type: realms
    scope_name: realm_foo
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6

- name: Share remote S3 target target_foo with realm realm_foo
  everpure.flashblade.purefb_resource_access:
    resource_type: targets
    resource_name: target_foo
    scope_type: realms
    scope_name: realm_foo
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6

- name: Share OIDC identity provider okta with realm realm_foo
  everpure.flashblade.purefb_resource_access:
    resource_type: sso/oidc/idps
    resource_name: okta
    scope_type: realms
    scope_name: realm_foo
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6

- name: Share SAML2 identity provider saml_foo with realm realm_foo
  everpure.flashblade.purefb_resource_access:
    resource_type: sso/saml2/idps
    resource_name: saml_foo
    scope_type: realms
    scope_name: realm_foo
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6

- name: Revoke the subnet delegation (the subnet itself is not deleted)
  everpure.flashblade.purefb_resource_access:
    resource_type: subnets
    resource_name: subnet_foo
    scope_type: realms
    scope_name: realm_foo
    state: absent
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6
"""

RETURN = r"""
"""

HAS_PYPURECLIENT = True
try:
    from pypureclient.flashblade import ResourceAccessPost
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
    get_error_message,
    get_rest_api_version,
    use_removed_object_name,
)

MINIMUM_API_VERSION = "2.19"

REALM_PREFIX_HINT = (
    "An array-level resource is shared under its own name, without a realm prefix."
)

# The resources Purity//FB 4.8 shares with a realm, by REST collection name,
# each with the read that finds one by its name
REALM_SHAREABLE = {
    "subnets": "get_subnets",
    "dns": "get_dns",
    "targets": "get_targets",
    "sso/oidc/idps": "get_sso_oidc_idps",
    "sso/saml2/idps": "get_sso_saml2_idps",
}

# Purity//FB 4.8 reads these by name whatever the case, but was seen to
# refuse a new resource access that names one in another case than it holds
EXACT_NAME_ON_CREATE = ("realms", "subnets", "dns", "targets", "sso/oidc/idps")

# What the look-up selects a resource access by: the attribute the filter
# names, and the option that holds its value
LOOKUP_TERMS = (
    ("resource.resource_type", "resource_type"),
    ("scope.name", "scope_name"),
    ("scope.resource_type", "scope_type"),
)

# What keeps a value out of the filter of the look-up of a revoke: a quote,
# a parenthesis and the control characters
NOT_IN_A_FILTER_TO_REVOKE = "'()" + "".join(chr(code) for code in range(32)) + chr(127)

ONE_NAME_MSG = (
    "{0} must be the name of one {1}: in {2} the array reads a comma as a "
    "separator of names."
)
ONE_REALM_MSG = (
    "scope_name must be the name of one realm: in {0} the array reads * as a "
    "pattern."
)


def _refuse_list_of_names(module):
    """Refuse a name that is not the name of one object, before any request

    The array reads a comma as a separator of names when it looks a name up,
    so a name with a comma is never the name of one realm or of one resource
    the array shares with a realm: the read of such a name answers for other
    objects than the one asked for, and no resource access is held under it.
    It reads a * in the name of a realm as a pattern, in the read of the
    realm and in the look-up of the resource access, so such a name answers
    for the realms the pattern matches and for their resource accesses. The
    look-up finds a realm scope whatever the case of the scope type, so the
    * is refused whatever its case.
    A scope type or a resource type the module does not read by name is left
    to the array.

    Only a resource access that is to exist is refused. To see that one is
    absent the module reads nothing by name, and the look-up returns a
    resource access only under the names and types of the task: no resource
    access is held under such a name, so the task finds none and reports no
    change, with the warning of _nothing_to_revoke().
    """
    if module.params["state"] == "absent":
        return
    scope_name = module.params["scope_name"]
    if module.params["scope_type"] == "realms" and "," in scope_name:
        module.fail_json(msg=ONE_NAME_MSG.format("scope_name", "realm", scope_name))
    if module.params["scope_type"].lower() == "realms" and "*" in scope_name:
        module.fail_json(msg=ONE_REALM_MSG.format(scope_name))
    resource_type = module.params["resource_type"]
    resource_name = module.params["resource_name"]
    if resource_type in REALM_SHAREABLE and "," in resource_name:
        module.fail_json(
            msg=ONE_NAME_MSG.format(
                "resource_name",
                "resource of type {0}".format(resource_type),
                resource_name,
            )
        )


def _access_text(module):
    """Name both ends of the resource access for a message"""
    return "{0} {1} and {2} {3}".format(
        module.params["scope_type"],
        module.params["scope_name"],
        module.params["resource_type"],
        module.params["resource_name"],
    )


def _realm_prefix_hint(module):
    """Hint for a realm-qualified resource name the array refused to share"""
    if (
        module.params["scope_type"] == "realms"
        and "::" in module.params["resource_name"]
    ):
        return REALM_PREFIX_HINT
    return ""


def _with_realm_prefix_hint(module, msg):
    """Add the hint for a realm-qualified resource name to a failure message"""
    hint = _realm_prefix_hint(module)
    if hint:
        if not msg.endswith("."):
            msg += "."
        msg = "{0} {1}".format(msg, hint)
    return msg


def _create_would_fail(module, reason):
    """Fail a check mode run for a create the array would refuse"""
    module.fail_json(
        msg=_with_realm_prefix_hint(
            module,
            "Create resource access between {0} would fail. {1}".format(
                _access_text(module), reason
            ),
        )
    )


def _not_verified(module, reason):
    """Warn that check mode predicts a create it could not verify"""
    if not reason.endswith("."):
        reason += "."
    module.warn(
        "Check mode did not verify the resource access between {0}: {1} The"
        " array decides when the request is sent.".format(_access_text(module), reason)
    )


def _read_by_name(module, blade, method, resource_type, name):
    """Read one end of a new resource access for check mode

    Returns the object the array holds under the name, whatever its case,
    or None when the read does not settle whether there is one. The array
    answers a create that names a missing realm or resource with the error
    of this read, so only that answer fails the task.
    """
    res = getattr(blade, method)(names=[name])
    if res.status_code == 200:
        # Names are unique on the array whatever their case. The answer can
        # hold other objects than the one asked for, as it does for a name
        # the array reads as a pattern: none of them is taken for it.
        for item in list(res.items):
            if (getattr(item, "name", None) or "").lower() == name.lower():
                return item
        _not_verified(
            module, "the array returned no {0} {1}".format(resource_type, name)
        )
        return None
    error = get_error_message(res)
    if "does not exist" in error.lower():
        _create_would_fail(module, "Error: {0}".format(error))
        return None
    _not_verified(
        module,
        "the read of {0} {1} failed. Error: {2}".format(resource_type, name, error),
    )
    return None


def _check_name_as_held(module, resource_type, given, found):
    """Compare a name of a new resource access with the name the array holds"""
    held = getattr(found, "name", None)
    if not held or held == given:
        return
    if resource_type in EXACT_NAME_ON_CREATE:
        _create_would_fail(
            module,
            "The array holds {0} {1} as {2} and creates a resource access only"
            " under the name as it holds it.".format(resource_type, given, held),
        )
        return
    _not_verified(
        module,
        "the array holds {0} {1} as {2} and may not find it under another"
        " case".format(resource_type, given, held),
    )


def _predict_create(module, blade):
    """Tell in check mode whether the array would accept a new resource access

    The array finds the realm and the resource of a new resource access by
    name and refuses the request when it holds no such realm or resource.
    The same reads are made here, so that check mode fails where the create
    request would. Everything they do not settle is left to the array and
    reported with a warning: no request the array might accept is refused.
    """
    resource_type = module.params["resource_type"]
    resource_name = module.params["resource_name"]
    scope_name = module.params["scope_name"]
    if module.params["scope_type"] != "realms":
        _not_verified(module, "the module can only check a scope of type realms")
        return
    realm = _read_by_name(module, blade, "get_realms", "realms", scope_name)
    if realm is not None:
        _check_name_as_held(module, "realms", scope_name, realm)
        if getattr(realm, "destroyed", False):
            _not_verified(module, "realm {0} is destroyed".format(scope_name))
    if resource_type not in REALM_SHAREABLE:
        _not_verified(
            module,
            "the module can only check a resource of type {0}".format(
                ", ".join(sorted(REALM_SHAREABLE))
            ),
        )
        return
    resource = _read_by_name(
        module, blade, REALM_SHAREABLE[resource_type], resource_type, resource_name
    )
    if resource is not None:
        _check_name_as_held(module, resource_type, resource_name, resource)
        if "::" in resource_name:
            _not_verified(
                module,
                "{0} {1} belongs to a realm, and the array is only known to"
                " share array-level resources".format(resource_type, resource_name),
            )


def _attribute_text(item, attribute):
    """Return a nested attribute of a resource access as lower-case text"""
    for part in attribute.split("."):
        item = getattr(item, part, None)
    return "" if item is None else str(item).lower()


def get_resource_access(module, blade):
    """Get resource access

    The filter of the look-up quotes each value, and the array has no escape
    for a quote inside one: the value would end the quoted text and the rest
    of it would be read as part of the query. A value with a quote is left
    out of the filter.

    The filter narrows the answer, it does not decide it: the array reads a
    * in a value as a pattern and a value in parentheses as a list of
    values, so the answer can hold other resource accesses than the one
    asked for. Only a resource access whose resource type, scope name and
    scope type are the ones of the task is returned, whatever their case,
    as the filter compares them.

    The array refuses a filter with a value that is written in parentheses
    without quoted entries. To see that a resource access is absent, a
    value with a parenthesis or a control character is left out of the
    filter as well, so the look-up is answered and the comparison decides.
    """
    terms = []
    compared = []
    unfiltered = "'"
    if module.params["state"] == "absent":
        unfiltered = NOT_IN_A_FILTER_TO_REVOKE
    for attribute, option in LOOKUP_TERMS:
        value = module.params[option]
        compared.append((attribute, value.lower()))
        if not any(char in value for char in unfiltered):
            terms.append("{0}='{1}'".format(attribute, value))
    kwargs = {"filter": " and ".join(terms)} if terms else {}
    res = blade.get_resource_accesses(**kwargs)
    if res.status_code != 200:
        if module.params["state"] == "present" and not module.check_mode:
            # Whether the access exists is not known, but the create request
            # can still be sent and the array accepts or refuses it.
            return False, False
        module.fail_json(
            msg="Get resource access between {0} failed. Error: {1}".format(
                _access_text(module), get_error_message(res)
            )
        )
    if res.total_item_count:
        items = [
            item
            for item in res.items
            if all(_attribute_text(item, key) == value for key, value in compared)
        ]
        wanted = module.params["resource_name"]
        for item in items:
            if item.resource.name == wanted:
                return True, item.id
        # Names are unique on the array whatever their case, and a resource
        # access is listed under the name the resource was created with.
        for item in items:
            if item.resource.name.lower() == wanted.lower():
                return True, item.id
    return False, False


def create_resource_access(module, blade):
    """Create a new resource_access"""
    changed = True
    if module.check_mode:
        _predict_create(module, blade)
    else:
        resource = ResourceAccessPost(
            resource={
                "name": module.params["resource_name"],
                "resource_type": module.params["resource_type"],
            },
            scope={
                "name": module.params["scope_name"],
                "resource_type": module.params["scope_type"],
            },
        )
        res = blade.post_resource_accesses_batch(items=[resource])
        if res.status_code != 200:
            msg = "Create resource access between {0} failed. Error: {1}".format(
                _access_text(module), get_error_message(res)
            )
            module.fail_json(msg=_with_realm_prefix_hint(module, msg))
    module.exit_json(changed=changed)


def delete_resource_access(module, blade, access_id):
    """Delete resource access"""
    changed = True
    if not module.check_mode:
        res = blade.delete_resource_accesses(ids=[access_id])
        if res.status_code != 200:
            module.fail_json(
                msg="Delete resource access between {0} failed. Error: {1}".format(
                    _access_text(module),
                    get_error_message(res),
                )
            )
    module.exit_json(changed=changed)


def _nothing_to_revoke(module):
    """End a revoke that found no resource access, without a change

    A scope name or a resource name that is empty or holds a comma, a * or
    a control character is not the name of one object, and the collection
    reports a removal under such a name with one warning. Here the warning
    is given when the task ends and not before the array is contacted: the
    look-up is made as for any other name and returns a resource access
    only under the names and types of the task, so whatever the array
    holds is compared, a look-up the array refuses still fails the task,
    and nothing the task does not name is revoked.
    """
    absent_unless_one_object_name(module, ["scope_name", "resource_name"])
    module.exit_json(changed=False)


def main():
    argument_spec = purefb_argument_spec()
    argument_spec.update(
        dict(
            resource_type=dict(type="str", required=True),
            resource_name=dict(type="str", required=True),
            state=dict(type="str", default="present", choices=["absent", "present"]),
            scope_type=dict(type="str", required=True),
            scope_name=dict(type="str", required=True),
        )
    )

    module = AnsibleModule(argument_spec, supports_check_mode=True)
    if not HAS_PYPURECLIENT:
        module.fail_json(msg="py-pure-client sdk is required for this module")

    state = module.params["state"]
    _refuse_list_of_names(module)
    # The array drops an empty entry of a list of names, so a name with a
    # stray comma is that name: a task that revokes looks the access up
    # under it.
    use_removed_object_name(module, ["scope_name", "resource_name"])
    blade = get_system(module)
    api_version = get_rest_api_version(blade)
    if LooseVersion(MINIMUM_API_VERSION) > LooseVersion(api_version):
        if state == "absent":
            # an array without resource accesses has none to revoke
            _nothing_to_revoke(module)
        module.fail_json(
            msg="Resource Access is not supported. Purity//FB 4.6.1, or higher, is required."
        )
    resource, access_id = get_resource_access(module, blade)

    if not resource and state == "present":
        create_resource_access(module, blade)
    elif resource and state == "absent":
        delete_resource_access(module, blade, access_id)
    elif state == "absent":
        _nothing_to_revoke(module)

    module.exit_json(changed=False)


if __name__ == "__main__":
    main()
