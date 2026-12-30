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
module: purefb_admin
version_added: '1.8.0'
short_description: Configure Everpure FlashBlade Global Admin settings
description:
- Set global admin settings for the FlashBlade
- Options that are omitted leave the corresponding setting unchanged.
author:
- Everpure Ansible Team (@sdodsley) <pure-ansible-team@everpuredata.com>
notes:
- The array only allows I(max_login) and I(lockout) to change between set
  and removed (0) together, so supply both in the same task when removing
  these rules or setting them again. A task that would change only one of
  them that way fails and changes nothing. Once both are set, each can be
  changed on its own.
options:
  max_login:
    description:
    - Maximum number of failed logins before account is locked
    - Range between 1 and 100
    - Use 0, together with I(lockout) 0, to remove the limit
    type: int
  min_password:
    description:
    - Minimum user password length
    - Range between 1 and 100
    type: int
  lockout:
    description:
    - Account lockout duration, in seconds, after max_login exceeded
    - Range between 1 second and 90 days (7776000 seconds)
    - Use 0, together with I(max_login) 0, to remove the lockout
    type: int
extends_documentation_fragment:
- everpure.flashblade.everpure.fb
"""

EXAMPLES = r"""
- name: Set global login parameters
  everpure.flashblade.purefb_admin:
    max_login: 5
    min_password: 10
    lockout: 300
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Remove the limit of login attempts and the lockout
  everpure.flashblade.purefb_admin:
    max_login: 0
    lockout: 0
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641
"""

RETURN = r"""
"""

HAS_PYPURECLIENT = True
try:
    from pypureclient.flashblade import AdminSetting
except ImportError:
    HAS_PYPURECLIENT = False


from ansible.module_utils.basic import AnsibleModule
from ansible_collections.everpure.flashblade.plugins.module_utils.purefb import (
    get_system,
    purefb_argument_spec,
)
from ansible_collections.everpure.flashblade.plugins.module_utils.common import (
    get_error_message,
)

PAIRED_RULES = (
    "max_login and lockout can only be removed (0) or set together: supply "
    "both in the same task, both 0 or both greater than 0"
)


def _get_settings(module, blade):
    """Return the Global Admin settings.

    A read the array refuses or fails is reported with the message of the
    array.
    """
    res = blade.get_admins_settings()
    if res.status_code != 200:
        module.fail_json(
            msg="Failed to read Global Admin settings. Error: {0}".format(
                get_error_message(res)
            )
        )
    items = list(res.items)
    if not items:
        module.fail_json(msg="The array returned no Global Admin settings.")
    return items[0]


def main():
    argument_spec = purefb_argument_spec()
    argument_spec.update(
        dict(
            max_login=dict(type="int"),
            min_password=dict(type="int", no_log=False),
            lockout=dict(type="int"),
        )
    )

    module = AnsibleModule(argument_spec, supports_check_mode=True)

    if not HAS_PYPURECLIENT:
        module.fail_json(msg="py-pure-client sdk is required for this module")
    if (
        module.params["lockout"] is not None
        and not 0 <= module.params["lockout"] <= 7776000
    ):
        module.fail_json(msg="Lockout must be between 0 and 7776000 seconds")
    if (
        module.params["min_password"] is not None
        and not 1 <= module.params["min_password"] <= 100
    ):
        module.fail_json(msg="Minimum password length must be between 1 and 100")
    if (
        module.params["max_login"] is not None
        and not 0 <= module.params["max_login"] <= 100
    ):
        module.fail_json(msg="Maximum login attempts must be between 0 and 100")
    # The array only lets the limit of login attempts and the lockout change
    # between set and removed together: one of them 0 and the other not can
    # never be applied.
    if (
        module.params["max_login"] is not None
        and module.params["lockout"] is not None
        and bool(module.params["max_login"]) != bool(module.params["lockout"])
    ):
        module.fail_json(msg=PAIRED_RULES)
    blade = get_system(module)
    changed = False
    # Settings that are omitted keep their current value. The array reports
    # a rule that is not set as an absent (null) field, and 0 is the value
    # that removes one: 0 for a rule that is not set changes nothing.
    current_settings = _get_settings(module, blade)
    lockout = getattr(current_settings, "lockout_duration", None)
    max_login = getattr(current_settings, "max_login_attempts", None)
    min_password = getattr(current_settings, "min_password_length", None)
    lockout_was_set = bool(lockout)
    max_login_was_set = bool(max_login)
    if (
        module.params["min_password"] is not None
        and min_password != module.params["min_password"]
    ):
        changed = True
        min_password = module.params["min_password"]
    if (
        module.params["lockout"] is not None
        and (lockout or 0) != module.params["lockout"] * 1000
    ):
        changed = True
        lockout = module.params["lockout"] * 1000
    if (
        module.params["max_login"] is not None
        and (max_login or 0) != module.params["max_login"]
    ):
        changed = True
        max_login = module.params["max_login"]
    # With one of the two options omitted the current settings decide: a
    # rule that would be set or removed while the other stays as it is, is
    # refused here, in check mode too.
    if (
        bool(lockout) != lockout_was_set or bool(max_login) != max_login_was_set
    ) and bool(lockout) != bool(max_login):
        module.fail_json(msg=PAIRED_RULES)

    if changed and not module.check_mode:
        admin = AdminSetting(
            min_password_length=min_password,
            max_login_attempts=max_login,
            lockout_duration=lockout,
        )

        res = blade.patch_admins_settings(admin_setting=admin)
        if res.status_code != 200:
            module.fail_json(
                msg="Failed to change Global Admin settings. Error: {0}".format(
                    get_error_message(res)
                )
            )
    module.exit_json(changed=changed)


if __name__ == "__main__":
    main()
