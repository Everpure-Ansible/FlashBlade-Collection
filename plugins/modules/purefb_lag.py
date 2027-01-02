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
module: purefb_lag
version_added: '1.7.0'
short_description: Manage FlashBlade Link Aggregation Groups
description:
- Maintain FlashBlade Link Aggregation Groups
author:
- Everpure Ansible Team (@sdodsley) <pure-ansible-team@everpuredata.com>
options:
  name:
    description:
    - Name of the Link Aggregation Group
    - This is the name of one LAG. A name that holds a comma, which the
      array reads as a list of names, is refused for I(state=present).
    type: str
    default: uplink
  state:
    description:
    - Define whether the LAG should be added or deleted
    - C(absent) deletes one LAG. No LAG has a I(name) that is empty or holds
      a comma, C(*) or a control character such as a line break, so for such
      a name the task reports no change, with a warning, and deletes nothing. A
      task that removes reads one name with a comma before or after it, such as
      C(name,), as that name, as the array does.
    default: present
    choices: [ absent, present ]
    type: str
  ports:
    description:
    - Name of network ports assigned to the LAG
    - Format should be CHx.ETHy, where CHx is the chassis number and
      ETHy is the ethernet port number.
    - Matched port pairs from each Fabric Module in the Chassis will
      be used.
    - A fully qualified port name of the form CHx.FMy.ETHz is also
      accepted and used as given.
    - White space around a port name and the letter case of the name are
      ignored, and a port that is given more than once is used once.
    - To modify required ports for a LAG specify only the ports required
      by the LAG. Any ports currently used by the LAG not specified will be
      disconnected from the LAG.
    - Required with I(state=present), where at least one port must be
      given. An empty list, and a list that holds an empty or blank entry,
      are refused.
    type: list
    elements: str
extends_documentation_fragment:
- everpure.flashblade.everpure.fb
"""

EXAMPLES = r"""
- name: Add LAG
  everpure.flashblade.purefb_lag:
    name: lag2
    ports:
      - ch1.eth2
    fb_url: 10.10.10.2
    api_token: T-68618f31-0c9e-4e57-aa44-5306a2cf10e3

- name: Upate LAG
  everpure.flashblade.purefb_lag:
    name: lag2
    ports:
      - ch1.eth2
      - ch1.eth4
    fb_url: 10.10.10.2
    api_token: T-68618f31-0c9e-4e57-aa44-5306a2cf10e3

- name: Delete LAG
  everpure.flashblade.purefb_lag:
    name: lag2
    state: absent
    fb_url: 10.10.10.2
    api_token: T-68618f31-0c9e-4e57-aa44-5306a2cf10e3
"""

RETURN = r"""
lag:
    description: A dictionary describing the LAG.
    type: dict
    returned: success
    contains:
        lag_speed:
            description: Combined speed of all ports in the LAG in Gb/s
            type: str
        port_speed:
            description: Configured speed of each port in the LAG in Gb/s
            type: str
        mac_address:
            description: Unique MAC address assigned to the LAG
            type: str
        status:
            description: Health status of the LAG.
            type: str
"""

HAS_PYPURECLIENT = True
try:
    from pypureclient.flashblade import Reference, LinkAggregationGroup
except ImportError:
    HAS_PYPURECLIENT = False

from ansible.module_utils.basic import AnsibleModule
from ansible_collections.everpure.flashblade.plugins.module_utils.purefb import (
    get_system,
    purefb_argument_spec,
)
from ansible_collections.everpure.flashblade.plugins.module_utils.common import (
    absent_unless_one_object_name,
    get_error_message,
    same_object_name,
)

PRECONFIGURED_LAG = "uplink"


def normalize_port(module, port):
    """Return the CHx.FMy.ETHz port names a requested port expands to

    CHx.ETHy expands to the matching port on both Fabric Modules. A fully
    qualified CHx.FMy.ETHz name, or an X-prefixed port, is used as given.
    """
    port = port.upper()
    if port[0] == "X":
        return [port]
    parts = port.split(".")
    if len(parts) == 3:
        return [port]
    if len(parts) != 2:
        module.fail_json(
            msg="Invalid port name {0}. Format must be CHx.ETHy".format(port)
        )
    return [f"{parts[0]}.FM1.{parts[1]}", f"{parts[0]}.FM2.{parts[1]}"]


def expand_ports(module):
    """Return the port names the ports given expand to, each one once

    A port can be given more than once: in another letter case, or as
    CHx.ETHy beside one of the CHx.FMy.ETHz ports it expands to. The first
    mention keeps its place.
    """
    return list(
        dict.fromkeys(
            norm
            for port in module.params["ports"]
            for norm in normalize_port(module, port)
        )
    )


def _single_name(module):
    """Refuse a name that the array does not read as the name of one LAG

    In a request the array reads a comma as a separator of names, so such a
    name reaches several LAGs at once while only one of them is compared.
    This module manages the one LAG that has the name given, so the name is
    refused before anything is read. A delete for such a name has ended
    before this: no LAG has that name, so there is nothing to delete.
    """
    name = module.params["name"]
    if name and "," in name:
        module.fail_json(
            msg="name must be the name of one Link Aggregation Group: in {0} "
            "the array reads a comma as a separator of names.".format(name)
        )


def _ports_given(module):
    """Refuse state=present when ports names no port or holds an empty entry

    The ports given replace the ports of the LAG, so an empty list would
    be sent as it is: a new LAG without a port, or an existing LAG that
    loses every port it holds. An entry that is empty or blank names no
    port either, whatever stands beside it. The task is refused before
    anything is read.
    """
    if module.params["state"] != "present":
        return
    ports = module.params["ports"]
    if not ports or not all(str(port).strip() for port in ports):
        module.fail_json(
            msg="ports must name at least one port when state is present, "
            "and no entry may be empty: the ports given replace the ports "
            "of Link Aggregation Group {0}.".format(module.params["name"])
        )


def _is_preconfigured(name):
    """Tell whether name is the name of the preconfigured LAG

    The array ignores white space around a name, so it is ignored here.
    """
    return str(name).strip().lower() == PRECONFIGURED_LAG


def _get_lags(module, blade, name=None):
    """Return the LAGs of the array, or only the LAG called name

    A named LAG that the array says does not exist gives an empty list. Any
    other read the array refuses or fails is reported with the message of
    the array.
    """
    if name is None:
        res = blade.get_link_aggregation_groups()
    else:
        res = blade.get_link_aggregation_groups(names=[name])
    if res.status_code != 200:
        error = get_error_message(res)
        if name is None:
            module.fail_json(msg="Failed to read the LAGs. Error: {0}".format(error))
        if "does not exist" in str(error).lower():
            return []
        module.fail_json(msg="Failed to read LAG {0}. Error: {1}".format(name, error))
    return list(res.items)


def get_used_ports(module, blade):
    """Return the names of all ports currently assigned to any LAG"""
    return [port.name for lag in _get_lags(module, blade) for port in (lag.ports or [])]


def delete_lag(module, blade, name):
    """Delete Link Aggregation Group, named as the array stores it"""
    changed = True
    if not module.check_mode:
        res = blade.delete_link_aggregation_groups(names=[name])
        if res.status_code != 200:
            module.fail_json(
                msg="Failed to delete LAG {0}. Error: {1}".format(
                    module.params["name"], get_error_message(res)
                )
            )
    module.exit_json(changed=changed)


def update_lag(module, blade, current_lag):
    """Update Link Aggregation Group"""
    changed = False
    lagfact = []

    # Get current LAG ports
    used_ports = [port.name for port in (current_lag.ports or [])]

    # Check if any requested port is already used in other LAGs
    all_current_ports = get_used_ports(module, blade)
    for port in module.params["ports"]:
        for norm_port in normalize_port(module, port):
            if norm_port in all_current_ports and norm_port not in used_ports:
                module.fail_json(
                    msg=f"Selected port {port.upper()} is currently in use by another LAG."
                )

    # Build list of new ports
    new_ports = expand_ports(module)
    ports_refs = [Reference(name=p) for p in new_ports]

    # Determine if change is needed
    if sorted(used_ports) != sorted(new_ports):
        changed = True
        if not module.check_mode:
            lag_obj = LinkAggregationGroup(ports=ports_refs)
            res = blade.patch_link_aggregation_groups(
                names=[module.params["name"]],
                link_aggregation_group=lag_obj,
            )
            if res.status_code != 200:
                module.fail_json(
                    msg=f"Failed to update LAG {module.params['name']}. Error: {get_error_message(res)}"
                )
            response = list(res.items)[0]
            lagfact = {
                "mac_address": response.mac_address,
                "port_speed": f"{response.port_speed / 1_000_000_000}Gb/s",
                "lag_speed": f"{response.lag_speed / 1_000_000_000}Gb/s",
                "status": response.status,
            }

    module.exit_json(changed=changed, lag=lagfact)


def create_lag(module, blade):
    """Create Link Aggregation Group"""
    changed = True
    lagfact = []
    used_ports = get_used_ports(module, blade)
    for lag_port in module.params["ports"]:
        for norm_port in normalize_port(module, lag_port):
            if norm_port in used_ports:
                module.fail_json(
                    msg="Selected port {0} is currently in use by another LAG.".format(
                        lag_port.upper()
                    )
                )
    ports = [Reference(name=final_port) for final_port in expand_ports(module)]
    link_aggregation_group = LinkAggregationGroup(ports=ports)
    if not module.check_mode:
        res = blade.post_link_aggregation_groups(
            names=[module.params["name"]], link_aggregation_group=link_aggregation_group
        )
        if res.status_code != 200:
            module.fail_json(
                msg="Failed to create LAG {0}. Error: {1}".format(
                    module.params["name"],
                    get_error_message(res),
                )
            )
        else:
            response = list(res.items)[0]
            lagfact = {
                "mac_address": response.mac_address,
                "port_speed": str(response.port_speed / 1000000000) + "Gb/s",
                "lag_speed": str(response.lag_speed / 1000000000) + "Gb/s",
                "status": response.status,
            }
    module.exit_json(changed=changed, lag=lagfact)


def main():
    argument_spec = purefb_argument_spec()
    argument_spec.update(
        dict(
            state=dict(type="str", default="present", choices=["absent", "present"]),
            name=dict(type="str", default="uplink"),
            ports=dict(type="list", elements="str"),
        )
    )

    required_if = [["state", "present", ["ports"]]]

    module = AnsibleModule(
        argument_spec, required_if=required_if, supports_check_mode=True
    )

    if not HAS_PYPURECLIENT:
        module.fail_json(msg="py-pure-client sdk is required for this module")

    # No LAG has a name that is empty or holds a comma, * or a control
    # character: for state=absent such a LAG is absent, which is settled
    # before the array is contacted.
    absent_unless_one_object_name(module, ["name"])
    # A task that creates or changes names one LAG.
    _single_name(module)
    # A LAG that is to exist holds at least one port, and every entry names one.
    _ports_given(module)
    blade = get_system(module)
    state = module.params["state"]

    current_lags = _get_lags(module, blade, module.params["name"])
    exists = bool(current_lags)
    if module.params["ports"]:
        # White space around a port name is not part of the name. Remove
        # duplicates: the same port under another spelling is removed where
        # the names are expanded.
        module.params["ports"] = list(
            dict.fromkeys(str(port).strip() for port in module.params["ports"])
        )
    if not exists and state == "present":
        create_lag(module, blade)
    elif exists and state == "present":
        update_lag(module, blade, current_lags[0])
    elif exists and state == "absent":
        # The LAG the array returned decides, as well as the name given
        if _is_preconfigured(module.params["name"]) or any(
            _is_preconfigured(lag.name) for lag in current_lags
        ):
            module.fail_json(
                msg="Preconfigured Link Aggregation Group cannot be deleted"
            )
        elif len(current_lags) > 1:
            # Nothing in the task picks one of them, so none is deleted
            module.fail_json(
                msg="LAG {0} was not deleted: the array answered the name "
                "with {1} Link Aggregation Groups.".format(
                    module.params["name"], len(current_lags)
                )
            )
        else:
            # The read finds a LAG whatever the letter case of the name and
            # the white space around it, so the delete names it as the array
            # stores it. A LAG the array returns under any other name is
            # addressed as the task names it, which leaves the meaning of
            # that name to the array.
            stored_name = current_lags[0].name
            if not same_object_name(stored_name, module.params["name"]):
                stored_name = module.params["name"]
            delete_lag(module, blade, stored_name)

    module.exit_json(changed=False)


if __name__ == "__main__":
    main()
