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
module: purefb_syslog
version_added: '1.4.0'
short_description: Configure Everpure FlashBlade syslog settings
description:
- Configure syslog configuration for Everpure FlashBlades.
- Add or delete an individual syslog server to the existing
  list of serves.
author:
- Everpure Ansible Team (@sdodsley) <pure-ansible-team@everpuredata.com>
options:
  name:
    description:
    - Unique identifier for the syslog server address
    - The array matches the name without regard to letter case and ignores
      white space around it, and so does the module.
    - This is the name of one syslog server. A name that holds a comma, which
      the array reads as a list of names, is refused for C(present) and
      C(test).
    - With I(state=absent) a value that cannot be the name of one syslog
      server, because it is empty or holds a comma or C(*), removes nothing.
      The task reports no change and a warning. A task that removes reads one
      name with a comma before or after it, such as C(name,), as that name, as
      the array does.
    type: str
    required: true
  state:
    description:
    - Create update, delete or test syslog servers configuration
    - C(test) fails if I(name) is not a configured syslog server.
    - The array tests every configured syslog server, not only I(name), and
      C(test) returns the results of I(name) in C(test_response).
    - In check mode C(test) sends no test, C(test_response) is empty and a
      message says that the server was not tested.
    default: present
    type: str
    choices: [ absent, present, test ]
  protocol:
    description:
    - Protocol which server uses
    type: str
    choices: [ tcp, tls, udp ]
  port:
    description:
    - Port at which the server is listening. If no port is specified
      the system will use 514
    type: str
  address:
    description:
    - Syslog server address.
      This field supports IPv4 or FQDN.
      An invalid IP addresses will cause the module to fail.
      No validation is performed for FQDNs.
    type: str
  services:
    description:
    - Syslog service type(s)
    type: list
    elements: str
    choices: [ management, data-audit ]
    default: management
extends_documentation_fragment:
- everpure.flashblade.everpure.fb
"""

EXAMPLES = r"""
- name: Delete existing syslog server entries
  everpure.flashblade.purefb_syslog:
    name: syslog1
    state: absent
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Set array syslog servers
  everpure.flashblade.purefb_syslog:
    state: present
    name: syslog1
    services:
      - data-audit
    address: syslog1.com
    protocol: udp
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641
"""

RETURN = r"""
test_response:
    description: Results of the syslog test for the server I(name), one
        entry per component that ran it. Empty in check mode, where no
        test is sent.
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
            description: Address of the syslog server the test was sent to.
            type: str
        enabled:
            description: Whether the syslog server is enabled, as the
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
            description: Name of the syslog server that was tested.
            type: str
"""


HAS_PYPURECLIENT = True
try:
    from pypureclient.flashblade import SyslogServerPost, SyslogServerPatch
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
)

SYSLOG_SERVICES_API = "2.14"


def _refuse_name_list(module):
    """Refuse a name that the array does not read as the name of one server.

    In a request the array reads a comma as a separator of names, so such a
    name is a list of syslog servers, or one server named with a stray
    comma. This module manages the one server that has the name given, so
    the name is refused before any request. A task that removes the server
    does not get here: no server has such a name, so it has nothing to
    remove.
    """
    name = module.params["name"]
    if "," in name:
        module.fail_json(
            msg="name must be the name of one syslog server: in {0} the array "
            "reads a comma as a separator of names.".format(name)
        )


def _get_syslog_server(module, blade):
    """Return the syslog server I(name), or None if it is not configured.

    The servers are listed and matched by name as the array matches names:
    without regard to case and ignoring white space around the name. A read
    the array refuses or fails is reported with the message of the array: it
    says nothing about the server.
    """
    res = blade.get_syslog_servers()
    if res.status_code != 200:
        module.fail_json(
            msg="Failed to list syslog servers. Error: {0}".format(
                get_error_message(res)
            )
        )
    wanted = module.params["name"].strip().lower()
    for server in list(res.items):
        if (server.name or "").strip().lower() == wanted:
            return server
    return None


def delete_syslog(module, blade, name):
    """Delete Syslog Server"""
    changed = True
    if not module.check_mode:
        res = blade.delete_syslog_servers(names=[name])
        if res.status_code != 200:
            module.fail_json(
                msg="Failed to remove syslog server {0}. Error: {1}".format(
                    name, get_error_message(res)
                )
            )

    module.exit_json(changed=changed)


def add_syslog(module, blade):
    """Add Syslog Server"""
    changed = False
    noport_address = module.params["protocol"] + "://" + module.params["address"]

    if module.params["port"]:
        full_address = noport_address + ":" + module.params["port"]
    else:
        full_address = noport_address
    api_version = get_rest_api_version(blade)

    changed = True
    if not module.check_mode:
        if LooseVersion(SYSLOG_SERVICES_API) <= LooseVersion(api_version):
            res = blade.post_syslog_servers(
                names=[module.params["name"]],
                syslog_server=SyslogServerPost(
                    uri=full_address, services=module.params["services"]
                ),
            )
            if res.status_code != 200:
                module.fail_json(
                    msg="Failed to add syslog server. Error: {0}".format(
                        get_error_message(res)
                    )
                )
        else:
            res = blade.post_syslog_servers(
                syslog_server=SyslogServerPost(uri=full_address),
                names=[module.params["name"]],
            )
            if res.status_code != 200:
                module.fail_json(
                    msg="Failed to add syslog server {0} - {1}. Error: {2}".format(
                        module.params["name"], full_address, get_error_message(res)
                    )
                )

    module.exit_json(changed=changed)


def update_syslog(module, blade, syslog_config):
    """Update Syslog Server"""
    changed = False
    api_version = get_rest_api_version(blade)
    if LooseVersion(SYSLOG_SERVICES_API) > LooseVersion(api_version):
        module.exit_json(
            msg="Purity//FB needs upgrading to support modification of existing syslog server"
        )
    noport_address = module.params["protocol"] + "://" + module.params["address"]

    if module.params["port"]:
        full_address = noport_address + ":" + module.params["port"]
    else:
        full_address = noport_address
    new_uri = syslog_config.uri
    if full_address != new_uri:
        changed = True
        new_uri = full_address
    new_services = syslog_config.services
    if module.params["services"] != new_services:
        changed = True
        new_services = module.params["services"]
    if changed and not module.check_mode:
        res = blade.patch_syslog_servers(
            names=[syslog_config.name],
            syslog_server=SyslogServerPatch(uri=new_uri, services=new_services),
        )
        if res.status_code != 200:
            module.fail_json(
                msg="Updating syslog server {0} failed. Error: {1}".format(
                    syslog_config.name, get_error_message(res)
                )
            )
    module.exit_json(changed=changed)


def test_syslog(module, blade, name):
    """Test syslog configuration"""
    test_response = []
    # The syslog test endpoint takes no names filter, so the array tests
    # every configured server; only the results for I(name) are returned.
    # Check mode therefore sends no test and returns an empty list of results.
    if module.check_mode:
        module.exit_json(
            changed=False,
            test_response=test_response,
            msg="Syslog server {0} was not tested: check mode sends no syslog "
            "test, because the array tests every configured syslog "
            "server.".format(name),
        )
    res = blade.get_syslog_servers_test()
    if res.status_code != 200:
        module.fail_json(
            msg="Failed to test syslog server {0}. Error: {1}".format(
                name, get_error_message(res)
            )
        )
    for component in list(res.items):
        if getattr(component.resource, "name", None) != name:
            continue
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
            address=dict(type="str"),
            protocol=dict(type="str", choices=["tcp", "tls", "udp"]),
            port=dict(type="str"),
            name=dict(type="str", required=True),
            services=dict(
                type="list",
                elements="str",
                choices=["management", "data-audit"],
                default=["management"],
            ),
            state=dict(
                type="str", default="present", choices=["absent", "present", "test"]
            ),
        )
    )

    required_if = [["state", "present", ["address", "protocol"]]]

    module = AnsibleModule(
        argument_spec, required_if=required_if, supports_check_mode=True
    )

    # A removal of something that no syslog server can be called removes
    # nothing.
    absent_unless_one_object_name(module, ["name"])
    _refuse_name_list(module)

    blade = get_system(module)

    state = module.params["state"]
    server = _get_syslog_server(module, blade)
    exists = server is not None

    if state == "absent" and exists:
        delete_syslog(module, blade, server.name)
    elif state == "present" and exists:
        update_syslog(module, blade, server)
    elif state == "present":
        add_syslog(module, blade)
    elif state == "test" and exists:
        test_syslog(module, blade, server.name)
    elif state == "test":
        module.fail_json(
            msg="Syslog server {0} is not configured".format(module.params["name"])
        )

    module.exit_json(changed=False)


if __name__ == "__main__":
    main()
