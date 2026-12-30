#!/usr/bin/python
# -*- coding: utf-8 -*-

# (c) 2018, Simon Dodsley (simon@everpuredata.com)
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
module: purefb_ra
version_added: '1.0.0'
short_description: Enable or Disable Everpure FlashBlade Remote Assist
description:
- Enablke or Disable Remote Assist for a Everpure FlashBlade.
author:
- Everpure Ansible Team (@sdodsley) <pure-ansible-team@everpuredata.com>
options:
  state:
    description:
    - Define state of remote assist
    - When set to I(enable) the RA port can be exposed using the
      I(debug) module.
    type: str
    default: present
    choices: [ present, absent, test ]
  duration:
    description:
    - Specifies the duration of the remote-assist session in hours
    - It determines the length of time the session will remain active after
      it's initiated.
    - If not set, a session is opened for 24 hours and a session that is
      already open is left as it is, whatever its duration.
    - The array takes the duration only when a session is opened. If a
      session is already open with another duration than the one set here
      the task fails; close the session with I(state) set to C(absent)
      before opening one with a new duration.
    type: int
    version_added: '1.18.0'
extends_documentation_fragment:
- everpure.flashblade.everpure.fb
"""

EXAMPLES = r"""
- name: Enable Remote Assist port
  everpure.flashblade.purefb_ra:
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6
- name: Disable Remote Assist port
  everpure.flashblade.purefb_ra:
    state: absent
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6
"""

RETURN = r"""
test_response:
    description: Result of the Remote Assist connectivity test, one entry per
        component that ran it.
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
            description: Destination the component tried to reach.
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
"""

HAS_PYPURECLIENT = True
try:
    from pypureclient.flashblade import Support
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
    get_error_message,
    get_rest_api_version,
)
from ansible_collections.everpure.flashblade.plugins.module_utils.common import (
    get_error_message,
)

DURATION_API = "2.14"
DEFAULT_DURATION = 24
HOUR_MS = 3600000


def _get_support(module, blade):
    """Return the support settings of the array.

    A read the array refuses or fails is reported with the message of the
    array.
    """
    res = blade.get_support()
    if res.status_code != 200:
        module.fail_json(
            msg="Failed to read the support settings. Error: {0}".format(
                get_error_message(res)
            )
        )
    items = list(res.items)
    if not items:
        module.fail_json(msg="The array returned no support settings.")
    return items[0]


def _check_open_session(module, support):
    """Fail when the open session has another duration than the task gives.

    The array takes the duration only when a session is opened, so a new
    duration cannot be applied to the session that is open. A task that
    gives no duration accepts the open session as it is, and so does an
    array that does not report the duration of its session.
    """
    wanted = module.params["duration"]
    current = getattr(support, "remote_assist_duration", None)
    if wanted is None or not current:
        return
    if wanted * HOUR_MS != current:
        module.fail_json(
            msg="A Remote Assist session is open with a duration of {0:g} "
            "hours. The duration is set when a session is opened and cannot "
            "be changed to {1} hours: close the session with state absent, "
            "then open it again.".format(current / HOUR_MS, wanted)
        )


def enable_ra(module, blade):
    """Enable Remote Assist"""
    changed = True
    if not module.check_mode:
        api_version = get_rest_api_version(blade)
        if LooseVersion(DURATION_API) <= LooseVersion(api_version):
            duration = module.params["duration"]
            if duration is None:
                duration = DEFAULT_DURATION
            duration = duration * HOUR_MS
            ra_settings = Support(
                remote_assist_active=True, remote_assist_duration=duration
            )
        else:
            ra_settings = Support(remote_assist_active=True)
        res = blade.patch_support(support=ra_settings)
        if res.status_code != 200:
            module.fail_json(
                msg="Enabling Remote Assist failed. Error: {0}".format(
                    get_error_message(res)
                )
            )
    module.exit_json(changed=changed)


def disable_ra(module, blade):
    """Disable Remote Assist"""
    changed = True
    if not module.check_mode:
        ra_settings = Support(remote_assist_active=False)
        res = blade.patch_support(support=ra_settings)
        if res.status_code != 200:
            module.fail_json(
                msg="Disabling Remote Assist failed. Error: {0}".format(
                    get_error_message(res)
                )
            )
    module.exit_json(changed=changed)


def test_ra(module, blade):
    """Test support/remote assist configuration"""
    test_response = []
    res = blade.get_support_test(test_type="remote-assist")
    if res.status_code != 200:
        module.fail_json(
            msg="Testing Remote Assist failed. Error: {0}".format(
                get_error_message(res)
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
            }
        )
    module.exit_json(changed=False, test_response=test_response)


def main():
    argument_spec = purefb_argument_spec()
    argument_spec.update(
        dict(
            state=dict(
                type="str", default="present", choices=["present", "absent", "test"]
            ),
            duration=dict(type="int"),
        )
    )

    module = AnsibleModule(argument_spec, supports_check_mode=True)

    blade = get_system(module)

    if not HAS_PYPURECLIENT:
        module.fail_json(msg="pypureclient SDK is required for this module")
    support = _get_support(module, blade)
    active = support.remote_assist_active
    if module.params["state"] == "present" and active:
        _check_open_session(module, support)
    if module.params["state"] == "present" and not active:
        enable_ra(module, blade)
    elif module.params["state"] == "absent" and active:
        disable_ra(module, blade)
    elif module.params["state"] == "test":
        test_ra(module, blade)
    module.exit_json(changed=False)


if __name__ == "__main__":
    main()
