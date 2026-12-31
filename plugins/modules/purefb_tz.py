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
module: purefb_tz
version_added: '1.10.0'
short_description: Configure Everpure FlashBlade timezone
description:
- Configure the timezone for a Everpure FlashBlade.
- Fleet context on array settings requires FlashBlade REST API version 2.30
  or later (Purity//FB 4.8.8+).
author:
- Everpure Ansible Team (@sdodsley) <pure-ansible-team@everpuredata.com>
options:
  timezone:
    description:
    - If not provided, the module will attempt to get the current local timezone from the server
    type: str
  context:
    description:
    - Name of fleet member on which to perform the operation.
    - This requires the array receiving the request is a member of a fleet
      and the context name to be a member of the same fleet.
    - The task fails when the array named here is not in the fleet, and
      when the value names more than one array.
    - Requires FlashBlade REST API version 2.30 or later (Purity//FB 4.8.8+).
    type: str
    default: ""
    version_added: '1.30.0'
extends_documentation_fragment:
- everpure.flashblade.everpure.fb
"""

EXAMPLES = r"""
- name: Set FlashBlade Timezone to Americas/Los_Angeles
  everpure.flashblade.purefb_tz:
    timezone: "America/Los_Angeles"
    fb_url: 10.10.10.2
    api_token: T-68618f31-0c9e-4e57-aa44-5306a2cf10e3

- name: Set the timezone on a fleet member
  everpure.flashblade.purefb_tz:
    timezone: "Europe/London"
    context: fb-member-02
    fb_url: 10.10.10.2
    api_token: T-68618f31-0c9e-4e57-aa44-5306a2cf10e3
"""

RETURN = r"""
"""

HAS_PYPURECLIENT = True
try:
    from pypureclient import flashblade
except ImportError:
    HAS_PYPURECLIENT = False

HAS_PYTZ = True
try:
    import pytz
except ImportError:
    HAS_PYTZ = False

import os
import re
import platform

from ansible.module_utils.common.process import get_bin_path
from ansible.module_utils.facts.utils import get_file_content
from ansible.module_utils.basic import AnsibleModule
from ansible_collections.everpure.flashblade.plugins.module_utils.purefb import (
    get_system,
    purefb_argument_spec,
)
from ansible_collections.everpure.flashblade.plugins.module_utils.common import (
    _findstr,
    context_not_in_fleet,
    get_error_message,
    get_rest_api_version,
)
from ansible_collections.everpure.flashblade.plugins.module_utils.version import (
    LooseVersion,
)

# context_names arrived on GET /arrays at REST 2.22 and on PATCH /arrays at 2.30
GET_CONTEXT_API_VERSION = "2.22"
PATCH_CONTEXT_API_VERSION = "2.30"


def _get_local_tz(module, timezone="UTC"):
    """
    We will attempt to get the local timezone of the server running the module and use that.
    If we can't get the timezone then we will set the default to be UTC

    Linnux has been tested and other opersting systems should be OK.
    Failures cause assumption of UTC

    Windows is not supported and will assume UTC
    """
    if platform.system() == "Linux":
        timedatectl = get_bin_path("timedatectl")
        if timedatectl is not None:
            rcode, stdout, _stderr = module.run_command(timedatectl)
            if rcode == 0 and stdout:
                line = _findstr(stdout, "Time zone")
                full_tz = line.split(":", 1)[1].rstrip()
                timezone = full_tz.split()[0]
                return timezone
            module.warn("Incorrect timedatectl output. Timezone will be set to UTC")
        else:
            if os.path.exists("/etc/timezone"):
                timezone = get_file_content("/etc/timezone")
            else:
                module.warn("Could not find /etc/timezone. Assuming UTC")

    elif platform.system() == "SunOS":
        if os.path.exists("/etc/default/init"):
            for line in get_file_content("/etc/default/init", "").splitlines():
                if line.startswith("TZ="):
                    timezone = line.split("=", 1)[1]
                    return timezone
        else:
            module.warn("Could not find /etc/default/init. Assuming UTC")

    elif re.match("^Darwin", platform.platform()):
        systemsetup = get_bin_path("systemsetup")
        if systemsetup is not None:
            rcode, stdout, _stderr = module.execute(systemsetup, "-gettimezone")
            if rcode == 0 and stdout:
                timezone = stdout.split(":", 1)[1].lstrip()
            else:
                module.warn("Could not run systemsetup. Assuming UTC")
        else:
            module.warn("Could not find systemsetup. Assuming UTC")

    elif re.match("^(Free|Net|Open)BSD", platform.platform()):
        if os.path.exists("/etc/timezone"):
            timezone = get_file_content("/etc/timezone")
        else:
            module.warn("Could not find /etc/timezone. Assuming UTC")

    elif platform.system() == "AIX":
        aix_oslevel = int(platform.version() + platform.release())
        if aix_oslevel >= 61:
            if os.path.exists("/etc/environment"):
                for line in get_file_content("/etc/environment", "").splitlines():
                    if line.startswith("TZ="):
                        timezone = line.split("=", 1)[1]
                        return timezone
            else:
                module.warn("Could not find /etc/environment. Assuming UTC")
        else:
            module.warn(
                "Cannot determine timezone when AIX os level < 61. Assuming UTC"
            )

    else:
        module.warn("Could not find /etc/timezone. Assuming UTC")

    return timezone


def _context_kwargs(module, api_version, min_version):
    """Return context_names kwargs when a context is set and the method takes it.

    The constants record where the SDK gained the kwarg (GET /arrays at REST
    2.22, PATCH /arrays at 2.30). main() refuses a context on any array below
    2.30 before either call, so both gates are met whenever a context reaches
    this helper; the per-method gate stays as a guard against handing the SDK
    a kwarg its signature does not have.
    """
    if module.params["context"] and LooseVersion(min_version) <= LooseVersion(
        api_version
    ):
        return {"context_names": [module.params["context"]]}
    return {}


def set_timezone(module, blade, api_version):
    """Set timezone"""
    changed = True
    if not module.check_mode:
        res = blade.patch_arrays(
            flashblade.Array(time_zone=module.params["timezone"]),
            **_context_kwargs(module, api_version, PATCH_CONTEXT_API_VERSION)
        )
        if res.status_code != 200:
            module.fail_json(
                msg="Failed to set timezone. Error: {0}".format(get_error_message(res))
            )

    module.exit_json(changed=changed)


def main():
    argument_spec = purefb_argument_spec()
    argument_spec.update(
        dict(
            timezone=dict(type="str"),
            context=dict(type="str", default=""),
        )
    )

    module = AnsibleModule(argument_spec, supports_check_mode=True)

    if not HAS_PYPURECLIENT:
        module.fail_json(msg="py-pure-client sdk is required for this module")
    if not HAS_PYTZ:
        module.fail_json(msg="pytz is required for this module")

    blade = get_system(module)
    api_version = get_rest_api_version(blade)
    if module.params["context"] and LooseVersion(
        PATCH_CONTEXT_API_VERSION
    ) > LooseVersion(api_version):
        module.fail_json(
            msg=(
                "context requires FlashBlade REST version {0} or later "
                "(Purity//FB 4.8.8+); this array supports {1}"
            ).format(PATCH_CONTEXT_API_VERSION, api_version)
        )

    if not module.params["timezone"]:
        module.params["timezone"] = _get_local_tz(module)
        if module.params["timezone"] not in pytz.all_timezones_set:
            module.fail_json(
                msg="Timezone {0} is not valid".format(module.params["timezone"])
            )

    res = blade.get_arrays(
        **_context_kwargs(module, api_version, GET_CONTEXT_API_VERSION)
    )
    if res.status_code != 200:
        # The first request that carries the context of the task: an array
        # that is not in the fleet is reported as that.
        not_in_fleet = context_not_in_fleet(res, module.params["context"])
        if not_in_fleet:
            module.fail_json(msg=not_in_fleet)
        module.fail_json(
            msg="Failed to get array settings. Error: {0}".format(
                get_error_message(res)
            )
        )
    arrays = list(res.items)
    if module.params["context"] and len(arrays) != 1:
        # The time zone of the first array would decide for the others,
        # and the change would be sent to all of them.
        module.fail_json(
            msg=(
                "Context {0} matched {1} arrays. "
                "The context must name a single fleet member."
            ).format(module.params["context"], len(arrays))
        )
    current_tz = arrays[0].time_zone
    if current_tz != module.params["timezone"]:
        set_timezone(module, blade, api_version)

    module.exit_json(changed=False)


if __name__ == "__main__":
    main()
