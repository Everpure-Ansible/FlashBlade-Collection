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
module: purefb_snmp_mgr
version_added: '1.0.0'
short_description: Configure FlashBlade SNMP Managers
description:
- Manage SNMP managers on a Everpure FlashBlade.
- The array returns the SNMPv2c community string and the SNMPv3
  passphrases masked, so they cannot be compared. They are only sent when
  the SNMP version or another readable setting changes. A task that
  changes nothing but the community string or a passphrase reports no
  change.
author:
- Everpure Ansible Team (@sdodsley) <pure-ansible-team@everpuredata.com>
options:
  name:
    description:
    - Name of SNMP Manager
    - The array reads a manager by the exact spelling of its name and keeps
      the names unique without regard to letter case. A name that differs
      only in letter case from a manager the array holds is refused for
      C(present) and C(test), in check mode too.
    - With I(state=absent) such a name is the name of no manager. Nothing is
      removed, the task reports no change and a warning names the manager
      the array holds.
    - With I(state=absent) a value that cannot be the name of one manager,
      because it is empty or holds a comma or C(*), removes nothing. The
      task reports no change and a warning. A task that removes reads one name
      with a comma before or after it, such as C(name,), as that name, as the
      array does.
    required: true
    type: str
  state:
    description:
    - Create, delete or test SNMP manager
    - C(absent) reports a manager that does not exist as unchanged and does
      not check the other options.
    - C(test) sends a test trap to the manager and returns the results as
      C(test_response). In check mode no test trap is sent,
      C(test_response) is empty and a message says that the manager was
      not tested.
    type: str
    default: present
    choices: [ absent, present, test ]
  auth_passphrase:
    type: str
    description:
    - SNMPv3 only. Passphrase of 8 - 32 characters.
  auth_protocol:
    type: str
    description:
    - SNMP v3 only. Hash algorithm to use
    choices: [ MD5, SHA ]
  community:
    type: str
    description:
    - SNMP v2c only. Manager community ID. Between 1 and 32 characters long.
  host:
    type: str
    description:
    - IPv4 or IPv6 address or FQDN to send trap messages to.
  user:
    type: str
    description:
    - SNMP v3 only. User ID recognized by the specified SNMP manager.
      Must be between 1 and 32 characters.
  version:
    type: str
    description:
    - Version of SNMP protocol to use for the manager.
    choices: [ v2c, v3 ]
  notification:
    type: str
    description:
    - Action to perform on event.
    default: trap
    choices: [ inform, trap ]
  privacy_passphrase:
    type: str
    description:
    - SNMPv3 only. Passphrase to encrypt SNMP messages.
      Must be between 8 and 63 non-space ASCII characters.
  privacy_protocol:
    type: str
    description:
    - SNMP v3 only. Encryption protocol to use
    choices: [ AES, DES ]
extends_documentation_fragment:
- everpure.flashblade.everpure.fb
"""

EXAMPLES = r"""
- name: Delete existing SNMP manager
  everpure.flashblade.purefb_snmp_mgr:
    name: manager1
    state: absent
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6
- name: Create v2c SNMP manager
  everpure.flashblade.purefb_snmp_mgr:
    name: manager1
    community: public
    host: 10.21.22.23
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6
- name: Create v3 SNMP manager
  everpure.flashblade.purefb_snmp_mgr:
    name: manager2
    version: v3
    auth_protocol: MD5
    auth_passphrase: password
    host: 10.21.22.23
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6
- name: Update existing SNMP manager
  everpure.flashblade.purefb_snmp_mgr:
    name: manager1
    community: private
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6
"""

RETURN = r"""
test_response:
    description: Results of the SNMP test for the manager I(name), one
        entry per component that ran it. Empty in check mode, where no
        test trap is sent.
    type: list
    elements: dict
    returned: when I(state) is C(test)
    contains:
        component_address:
            description: Address of the component that ran the test.
            type: str
        component_name:
            description: Name of the component that ran the test.
            type: str
        description:
            description: Description of the test.
            type: str
        destination:
            description: Destination the test trap was sent to.
            type: str
        enabled:
            description: Whether the tested service is enabled, as the
                string C(true) or C(false).
            type: str
        result_details:
            description: Additional details about the test result.
            type: str
        success:
            description: Whether the test succeeded, as the string C(true)
                or C(false).
            type: str
        test_type:
            description: Type of test that was run.
            type: str
        resource_name:
            description: Name of the SNMP manager that was tested.
            type: str
"""


HAS_PYPURECLIENT = True
try:
    from pypureclient.flashblade import SnmpManager, SnmpV2c, SnmpV3
except ImportError:
    HAS_PYPURECLIENT = False


from ansible.module_utils.basic import AnsibleModule
from ansible.module_utils.common.validation import (
    check_required_if,
    check_required_together,
)
from ansible_collections.everpure.flashblade.plugins.module_utils.purefb import (
    get_system,
    purefb_argument_spec,
)
from ansible_collections.everpure.flashblade.plugins.module_utils.common import (
    absent_unless_one_object_name,
    get_error_message,
    same_object_name,
)

# What a manager that is created, changed or tested needs. None of it decides
# anything for a removal, so it is checked for the other states only.
REQUIRED_TOGETHER = [
    ["auth_passphrase", "auth_protocol"],
    ["privacy_passphrase", "privacy_protocol"],
]
REQUIRED_IF = [
    ["version", "v2c", ["community", "host"]],
    ["version", "v3", ["host", "user"]],
]


def _check_required(module):
    """Fail when an option that the options given need is missing.

    The messages name options only, never a value: the community string and
    the passphrases are secrets.
    """
    given = dict(
        (option, value) for option, value in module.params.items() if value is not None
    )
    try:
        check_required_together(REQUIRED_TOGETHER, given)
        check_required_if(REQUIRED_IF, given)
    except TypeError as err:
        module.fail_json(msg=str(err))


def _readable(value):
    """Return value unless the array omitted or masked it.

    The community string and the passphrases are secrets: the array
    returns them as "****" (or not at all), so they can never be compared.
    """
    if value is None:
        return None
    if isinstance(value, str) and value and value.strip("*") == "":
        return None
    return value


def _list_managers(module, blade):
    """Return the SNMP managers of the array.

    A read the array refuses or fails is reported with the message of the
    array.
    """
    res = blade.get_snmp_managers()
    if res.status_code != 200:
        module.fail_json(
            msg="Failed to list SNMP managers. Error: {0}".format(
                get_error_message(res)
            )
        )
    return list(res.items)


def update_manager(module, blade):
    """Update SNMP Manager"""
    changed = False
    res = blade.get_snmp_managers(names=[module.params["name"]])
    if res.status_code != 200:
        module.fail_json(
            msg="Failed to get configuration for SNMP manager {0}. Error: {1}".format(
                module.params["name"], get_error_message(res)
            )
        )
    mgr = list(res.items)[0]
    version = module.params["version"] or mgr.version
    # The array returns both the v2c and v3 blocks whatever the active
    # version, with the community string and the passphrases masked as
    # "****". Only the readable attributes of the requested version are
    # compared; an omitted parameter keeps the current value, and the
    # secrets are sent whenever the version or a readable setting changes.
    current_attr = {
        "notification": getattr(mgr, "notification", None),
        "host": getattr(mgr, "host", None),
        "version": mgr.version,
    }
    new_attr = {
        "notification": module.params["notification"],
        "host": module.params["host"] or current_attr["host"],
        "version": version,
    }
    if version == "v2c":
        community = _readable(getattr(getattr(mgr, "v2c", None), "community", None))
        if community is not None:
            current_attr["community"] = community
            new_attr["community"] = module.params["community"] or community
    else:
        current_v3 = getattr(mgr, "v3", None)
        for attr in ("auth_protocol", "privacy_protocol", "user"):
            current_attr[attr] = getattr(current_v3, attr, None)
            new_attr[attr] = module.params[attr] or current_attr[attr]
    if current_attr != new_attr:
        changed = True
        if not module.check_mode:
            if version == "v2c":
                updated_v2c_attrs = None
                if module.params["community"]:
                    updated_v2c_attrs = SnmpV2c(community=module.params["community"])
                updated_v2c_manager = SnmpManager(
                    host=new_attr["host"],
                    notification=new_attr["notification"],
                    version="v2c",
                    v2c=updated_v2c_attrs,
                )
                res = blade.patch_snmp_managers(
                    names=[module.params["name"]], snmp_manager=updated_v2c_manager
                )
                if res.status_code != 200:
                    module.fail_json(
                        msg="Failed to update v2c SNMP manager {0}. Error: {1}".format(
                            module.params["name"], get_error_message(res)
                        )
                    )
            else:
                updated_v3_attrs = SnmpV3(
                    auth_protocol=module.params["auth_protocol"],
                    auth_passphrase=module.params["auth_passphrase"],
                    privacy_protocol=module.params["privacy_protocol"],
                    privacy_passphrase=module.params["privacy_passphrase"],
                    user=module.params["user"],
                )
                updated_v3_manager = SnmpManager(
                    host=new_attr["host"],
                    notification=new_attr["notification"],
                    version="v3",
                    v3=updated_v3_attrs,
                )
                res = blade.patch_snmp_managers(
                    names=[module.params["name"]], snmp_manager=updated_v3_manager
                )
                if res.status_code != 200:
                    module.fail_json(
                        msg="Failed to update v3 SNMP manager {0}. Error: {1}".format(
                            module.params["name"], get_error_message(res)
                        )
                    )

    module.exit_json(changed=changed)


def delete_manager(module, blade):
    """Delete SNMP Manager"""
    changed = True
    if not module.check_mode:
        res = blade.delete_snmp_managers(names=[module.params["name"]])
        if res.status_code != 200:
            module.fail_json(
                msg="Delete SNMP manager {0} failed. Error: {1}".format(
                    module.params["name"], get_error_message(res)
                )
            )
    module.exit_json(changed=changed)


def create_manager(module, blade):
    """Create SNMP Manager"""
    changed = True
    if not module.params["version"]:
        module.fail_json(msg="SNMP version required to create a new manager")
    if not module.check_mode:
        if module.params["version"] == "v2c":
            v2_attrs = SnmpV2c(community=module.params["community"])
            new_v2_manager = SnmpManager(
                host=module.params["host"],
                notification=module.params["notification"],
                version="v2c",
                v2c=v2_attrs,
            )
            res = blade.post_snmp_managers(
                names=[module.params["name"]], snmp_manager=new_v2_manager
            )
            if res.status_code != 200:
                module.fail_json(
                    msg="Failed to create v2c SNMP manager {0}. Error: {1}".format(
                        module.params["name"], get_error_message(res)
                    )
                )
        else:
            v3_attrs = SnmpV3(
                auth_protocol=module.params["auth_protocol"],
                auth_passphrase=module.params["auth_passphrase"],
                privacy_protocol=module.params["privacy_protocol"],
                privacy_passphrase=module.params["privacy_passphrase"],
                user=module.params["user"],
            )
            new_v3_manager = SnmpManager(
                host=module.params["host"],
                notification=module.params["notification"],
                version="v3",
                v3=v3_attrs,
            )
            res = blade.post_snmp_managers(
                names=[module.params["name"]], snmp_manager=new_v3_manager
            )
            if res.status_code != 200:
                module.fail_json(
                    msg="Failed to create v3 SNMP manager {0}. Error: {1}".format(
                        module.params["name"], get_error_message(res)
                    )
                )
    module.exit_json(changed=changed)


def test_manager(module, blade):
    """Test SNMP manager configuration

    The test sends a trap to the manager, so it is not run in check mode.
    """
    test_response = []
    if module.check_mode:
        module.exit_json(
            changed=False,
            test_response=test_response,
            msg="SNMP manager {0} was not tested: check mode sends no test "
            "trap.".format(module.params["name"]),
        )
    res = blade.get_snmp_managers_test(names=[module.params["name"]])
    if res.status_code != 200:
        module.fail_json(
            msg="Failed to test SNMP manager {0}. Error: {1}".format(
                module.params["name"], get_error_message(res)
            )
        )
    response = list(res.items)
    for component in response:
        if component.enabled:
            enabled = "true"
        else:
            enabled = "false"
        if component.success:
            success = "true"
        else:
            success = "false"
        test_response.append(
            {
                "component_address": component.component_address,
                "component_name": component.component_name,
                "description": component.description,
                "destination": component.destination,
                "enabled": enabled,
                "result_details": getattr(component, "result_details", ""),
                "success": success,
                "test_type": component.test_type,
                "resource_name": component.resource.name,
            }
        )
    module.exit_json(changed=False, test_response=test_response)


def main():
    argument_spec = purefb_argument_spec()
    argument_spec.update(
        dict(
            name=dict(type="str", required=True),
            host=dict(type="str"),
            state=dict(
                type="str", default="present", choices=["absent", "present", "test"]
            ),
            user=dict(type="str"),
            notification=dict(type="str", choices=["inform", "trap"], default="trap"),
            auth_passphrase=dict(type="str", no_log=True),
            auth_protocol=dict(type="str", choices=["MD5", "SHA"]),
            privacy_passphrase=dict(type="str", no_log=True),
            privacy_protocol=dict(type="str", choices=["AES", "DES"]),
            version=dict(type="str", choices=["v2c", "v3"]),
            community=dict(type="str", no_log=True),
        )
    )

    module = AnsibleModule(argument_spec, supports_check_mode=True)

    state = module.params["state"]
    # A removal of something that no manager can be called removes nothing.
    absent_unless_one_object_name(module, ["name"])
    if state != "absent":
        _check_required(module)

    blade = get_system(module)

    if not HAS_PYPURECLIENT:
        module.fail_json(msg="py-pure-client SDK is required for this module")

    name = module.params["name"]
    stored_names = [mgr.name for mgr in _list_managers(module, blade)]
    mgr_configured = name in stored_names
    if not mgr_configured and state == "absent":
        # The array reads a manager by the exact spelling of its name, so it
        # holds no manager of this name and nothing is removed. A manager
        # whose name differs in letter case or in white space around it is
        # another name to that read and is left alone.
        for stored_name in stored_names:
            if same_object_name(stored_name, name):
                module.warn(
                    "SNMP manager {0} does not exist. The array holds {1}, which "
                    "was not removed: use the stored spelling of the name to "
                    "remove it.".format(name, stored_name)
                )
                break
        module.exit_json(changed=False)
    if not mgr_configured:
        # The array reads a manager by the exact spelling of its name, and
        # refuses to create another spelling of a name it holds.
        for stored_name in stored_names:
            if stored_name.lower() == name.lower():
                module.fail_json(
                    msg="SNMP manager {0} is stored as {1}. "
                    "Use the stored spelling of the name.".format(name, stored_name)
                )
    if state != "absent" and module.params["version"] == "v3":
        if module.params["auth_passphrase"] and not (
            8 <= len(module.params["auth_passphrase"]) <= 32
        ):
            module.fail_json(msg="auth_password must be between 8 and 32 characters")
        if module.params["privacy_passphrase"] and not (
            8 <= len(module.params["privacy_passphrase"]) <= 63
        ):
            module.fail_json(msg="privacy_password must be between 8 and 63 characters")
    if state == "absent" and mgr_configured:
        delete_manager(module, blade)
    elif mgr_configured and state == "present":
        update_manager(module, blade)
    elif not mgr_configured and state == "present":
        create_manager(module, blade)
    elif state == "test" and mgr_configured:
        test_manager(module, blade)
    elif state == "test" and not mgr_configured:
        module.fail_json(
            msg="SNMP Manager {0} not configured".format(module.params["name"])
        )
    else:
        module.exit_json(changed=False)


if __name__ == "__main__":
    main()
