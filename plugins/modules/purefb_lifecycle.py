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
module: purefb_lifecycle
version_added: '1.4.0'
short_description: Manage FlashBlade object lifecycles
description:
- Manage lifecycles for object buckets
- A rule has at least one duration or a date. A task that would remove the
  last of them from an existing rule fails, delete the rule with
  I(state=absent) instead.
author:
- Everpure Ansible Team (@sdodsley) <pure-ansible-team@everpuredata.com>
options:
  state:
    description:
    - Create or delete lifecycle rule
    - C(absent) deletes the rule whatever the options for its durations,
      date and prefix hold. They are not used and not checked.
    - No bucket has a name that is empty or holds a comma or a C(*), and no
      rule has a name that is empty or holds a comma. For such a I(bucket)
      or I(name) C(absent) reports no change, with a warning, and deletes
      nothing.
    - C(absent) reports no change, with a message, when the array says that
      the bucket does not exist, which is also its answer when the account
      or the realm of the bucket does not exist. Any other failure to read
      the bucket fails the task.
    - The array gives the same answer to a realm-scoped administrator for
      every bucket outside its realm, so the module cannot tell such a
      bucket from one that does not exist.
    - When I(bucket) names a realm, C(absent) reads that realm before it
      reports no change. The task fails when the realm is not shown to the
      identity of the task, because the bucket may then exist and keep its
      rule. A realm that does not exist has no bucket, which is no change.
    default: present
    type: str
    choices: [ absent, present ]
  bucket:
    description:
    - Bucket the lifecycle rule applies to
    - For a bucket in a realm use C(realm::bucket). A realm-scoped
      administrator must use the realm-qualified name; a bare name is not
      placed in, or resolved to, the administrator's realm.
    - The name of one bucket is needed. A pattern or a list of names is
      refused, except with I(state=absent), see I(state). The letter case
      of the name does not matter.
    type: str
    required: true
  name:
    description:
    - Name of the lifecycle rule
    - The name is given without the bucket and without a realm.
    - The letter case of a rule name matters, C(Rule1) and C(rule1) are
      two rules.
    - A name that holds a comma is refused, the array reads it as a list of
      names. With I(state=absent) see I(state).
    - A C(*) is a character of the name like any other, never a pattern.
    - With I(state=absent) the blanks around the name are not part of it.
    type: str
    required: true
  enabled:
    description:
    - State of lifecycle rule
    type: bool
    default: true
  keep_previous_for:
    aliases: [ keep_for ]
    description:
    - Time after which previous versions will be marked expired.
    - Enter as days (d) or weeks (w). Range is 1 - 2147483647 days.
    - C(0d) removes the setting from an existing rule. A new rule is created
      without it.
    type: str
  keep_current_for:
    description:
    - Time after which current versions will be marked expired.
    - Enter as days (d) or weeks (w). Range is 1 - 2147483647 days.
    - On an existing rule this takes the place of a date set with
      I(keep_current_until).
    - C(0d) removes the setting from an existing rule, and with it a date
      set with I(keep_current_until). A new rule is created without it.
    version_added: "1.8.0"
    type: str
  keep_current_until:
    description:
    - Date after which current versions will be marked expired.
    - Enter as date in form YYYY-MM-DD.
    - On an existing rule this takes the place of a duration set with
      I(keep_current_for).
    - An empty string removes the date from an existing rule and leaves a
      duration set with I(keep_current_for) alone. A new rule is created
      without a date.
    - B(Note:) setting a date in the past will delete ALL objects with
      the value of I(prefix) as they are created.
    version_added: "1.8.0"
    type: str
  abort_uploads_after:
    description:
    - Duration of time after which incomplete multipart uploads will be aborted.
    - Enter as days (d) or weeks (w). Range is 1 - 2147483647 days.
    - C(0d) removes the setting from an existing rule. A new rule is created
      without it.
    version_added: "1.8.0"
    type: str
  prefix:
    description:
    - Object key prefix identifying one or more objects in the bucket
    - An empty string removes the prefix from an existing rule. When omitted
      the prefix of an existing rule is left unchanged.
    type: str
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
- name: Create a lifecycle rule called bar for bucket foo
  everpure.flashblade.purefb_lifecycle:
    name: bar
    bucket: foo
    keep_previous_for: 2d
    abort_uploads_after: 1d
    keep_current_until: 2020-11-23
    prefix: test
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6
- name: Create a lifecycle rule called bar for bucket foo in realm tenant1
  everpure.flashblade.purefb_lifecycle:
    name: bar
    bucket: tenant1::foo
    keep_current_for: 30d
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6
- name: Modify a lifecycle rule
  everpure.flashblade.purefb_lifecycle:
    name: bar
    bucket: foo
    keep_previous_for: 10d
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6
- name: Remove the prefix and the time for previous versions from a rule
  everpure.flashblade.purefb_lifecycle:
    name: bar
    bucket: foo
    keep_previous_for: 0d
    prefix: ""
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6
- name: Delete lifecycle rule foo from bucket foo
  everpure.flashblade.purefb_lifecycle:
    name: foo
    bucket: bar
    state: absent
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6
"""

RETURN = r"""
"""

HAS_PYPURECLIENT = True
try:
    from pypureclient.flashblade import (
        LifecycleRulePost,
        LifecycleRulePatch,
        ReferenceWritable,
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
from ansible_collections.everpure.flashblade.plugins.module_utils.time_utils import (
    TimeConversionError,
    time_to_milliseconds,
)
from ansible_collections.everpure.flashblade.plugins.module_utils.common import (
    absent_unless_one_object_name,
    context_not_in_fleet,
    fail_if_context_without_fleet,
    get_error_message,
    get_rest_api_version,
    local_array_name,
    one_object_name,
)
from datetime import datetime

CONTEXT_API_VERSION = "2.17"
# Realms arrived with REST 2.19; their read takes a fleet context from 2.24.
REALM_API_VERSION = "2.19"
REALM_CONTEXT_API_VERSION = "2.24"
# What the array answers when the object asked for is not there. Any other
# failed read is reported with the message of the array.
NOT_FOUND = "does not exist"
DURATIONS = ("keep_previous_for", "keep_current_for", "abort_uploads_after")


def _context_kwargs(module, api_version):
    """Return context_names kwargs when a fleet context applies, else {}"""
    if (
        LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
        and module.params["context"]
    ):
        return {"context_names": [module.params["context"]]}
    return {}


def _bucket_parts(module):
    """Return the parts of the bucket name, each under a label of its own.

    A bucket in a realm is realm::bucket. No bucket has a name with an
    empty part, such as realm1:: or ::bkt, and such a value is not empty as
    a whole, so the parts are what a removing task is checked by. Of the
    realms of the value the first that cannot be the name of a realm is
    returned.
    """
    pieces = module.params["bucket"].split("::")
    parts = {}
    realms = pieces[:-1]
    if realms:
        no_realm = [realm for realm in realms if one_object_name(realm) is None]
        parts["realm of bucket"] = (no_realm or realms)[0]
    parts["bucket"] = pieces[-1]
    return parts


def _absent_unless_rule_name(module):
    """End a removing task without a change for a name that no rule has.

    The name of a rule can hold a *. The array stores it and reads it as
    that character in every request, never as a pattern, so such a name is
    the name of one rule and goes to the array like any other. A name that
    is empty or holds a comma or a control character is the name of no
    rule, which the shared check says for the name without regard to its *.
    """
    if one_object_name(module.params["name"].replace("*", "x")) is None:
        absent_unless_one_object_name(module, ["name"])


def _check_one_name(module, option, kind):
    """Fail when the value of option holds a comma.

    The array reads a comma as a separator of names and answers a look-up
    of such a value with every object it names, so the task would no longer
    be about the one rule it names.

    A task with state absent never gets here with such a value: main() has
    ended it without a change, because no bucket and no rule has that name.
    """
    value = module.params[option]
    if value and "," in value:
        module.fail_json(
            msg="{0} {1} holds a comma, which the array reads as a separator "
            "of names. Give the name of one {2}.".format(option, value, kind)
        )


def _check_duration(module, option):
    """Fail when a duration is not a number of days or weeks"""
    value = module.params[option]
    if not value:
        return
    if value[-1:].lower() not in ["w", "d"]:
        module.fail_json(
            msg="'{0}' format incorrect - specify as 'd' or 'w'".format(option)
        )
    try:
        time_to_milliseconds(value)
    except TimeConversionError:
        module.fail_json(
            msg="'{0}' format incorrect - specify a whole number of days or "
            "weeks, for example 30d or 2w".format(option)
        )


def _duration(module, option):
    """Return a duration option in milliseconds, or None when it is not set.

    A zero means that the rule does not have the setting, which for a new
    rule is the same as an option that is not set.
    """
    if module.params[option]:
        return time_to_milliseconds(module.params[option]) or None
    return None


def _wanted_duration(module, option, current):
    """Return what the task asks of a duration of an existing rule.

    The value of the rule is kept when the option is not set. A zero removes
    the setting and asks nothing of a rule that does not have it.
    """
    if not module.params[option]:
        return current
    wanted = time_to_milliseconds(module.params[option])
    if not wanted and not current:
        return current
    return wanted


def _get_bucket(module, blade, api_version):
    """Return the bucket named by the task, or None when the array says that
    it does not exist.

    The array reads a name as a pattern and answers with every bucket that
    matches, whatever the letter case of the name. Only the bucket that has
    the name asked for is taken, never one that matches it some other way:
    an answer without that bucket fails the task. A context that names no
    array of the fleet is reported as that.
    """
    name = module.params["bucket"]
    res = blade.get_buckets(names=[name], **_context_kwargs(module, api_version))
    if res.status_code != 200:
        error = get_error_message(res)
        if NOT_FOUND in str(error).lower():
            return None
        module.fail_json(
            msg=context_not_in_fleet(res, module.params["context"])
            or "Failed to read bucket {0}. Error: {1}".format(name, error)
        )
    for bucket in list(res.items):
        if str(bucket.name).strip().lower() == name.strip().lower():
            return bucket
    module.fail_json(
        msg="Specified bucket {0} does not exist: the array read the name as a "
        "pattern. Give the name of one bucket.".format(name)
    )


def _check_realm_is_shown(module, blade, api_version):
    """Fail when the realm of the bucket is not shown to the identity of the task.

    The array answers "does not exist" for every bucket of a realm outside
    the scope of the identity, and lists such a realm as nothing. The bucket
    may then exist and keep its rule, so the rule cannot be taken as absent.
    A realm that does not exist has no bucket. A bucket name without a realm
    has no realm to read.
    """
    bucket = module.params["bucket"]
    realm = bucket.split("::", 1)[0].strip() if "::" in bucket else ""
    if not realm or LooseVersion(REALM_API_VERSION) > LooseVersion(api_version):
        return
    ctx = _context_kwargs(module, api_version)
    if ctx and LooseVersion(REALM_CONTEXT_API_VERSION) > LooseVersion(api_version):
        return
    res = blade.get_realms(names=[realm], **ctx)
    if res.status_code == 200:
        if not list(res.items):
            module.fail_json(
                msg="Bucket {0} cannot be looked up: realm {1} is not shown to "
                "the identity of this task.".format(bucket, realm)
            )
        return
    error = get_error_message(res)
    if NOT_FOUND not in str(error).lower():
        module.fail_json(
            msg="Failed to read realm {0}. Error: {1}".format(realm, error)
        )


def _get_rule(module, blade, api_version):
    """Return the rule named by the task, or None when it does not exist"""
    res = blade.get_lifecycle_rules(
        names=[module.params["bucket"] + "/" + module.params["name"]],
        **_context_kwargs(module, api_version)
    )
    if res.status_code != 200:
        error = get_error_message(res)
        if NOT_FOUND in str(error).lower():
            return None
        module.fail_json(
            msg="Failed to read lifecycle rule {0} for bucket {1}. Error: {2}".format(
                module.params["name"], module.params["bucket"], error
            )
        )
    items = list(res.items)
    if items:
        return items[0]
    return None


def _convert_date_to_epoch(module):
    try:
        unix_date = datetime.strptime(module.params["keep_current_until"], "%Y-%m-%d")
    except ValueError:
        module.fail_json(msg="Incorrect data format, should be YYYY-MM-DD")
    if unix_date < datetime.utcnow():
        module.warn(
            "This value of `keep_current_until` will permanently delete objects "
            "as they are created. Using this date is not recommended"
        )
    epoch_milliseconds = int((unix_date - datetime(1970, 1, 1)).total_seconds() * 1000)
    return epoch_milliseconds


def delete_rule(module, blade, rule):
    """Delete lifecycle rule, under the name the array returned for it"""
    changed = True
    api_version = get_rest_api_version(blade)
    if not module.check_mode:
        if (
            LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
            and module.params["context"]
        ):
            res = blade.delete_lifecycle_rules(
                names=[rule.name],
                context_names=[module.params["context"]],
            )
        else:
            res = blade.delete_lifecycle_rules(names=[rule.name])
        if res.status_code != 200:
            module.fail_json(
                msg="Failed to delete lifecycle rule {0} for bucket {1}. Error: {2}".format(
                    module.params["name"],
                    module.params["bucket"],
                    get_error_message(res),
                )
            )
    module.exit_json(changed=changed)


def create_rule(module, blade):
    """Create lifecycle policy"""
    changed = True
    api_version = get_rest_api_version(blade)
    if (
        not _duration(module, "keep_previous_for")
        and not module.params["keep_current_until"]
        and not _duration(module, "keep_current_for")
        and not _duration(module, "abort_uploads_after")
    ):
        module.fail_json(
            msg="At least one parameter is required to create a new lifecycle rule"
        )

    if not module.check_mode:
        attr = LifecycleRulePost(
            bucket=ReferenceWritable(name=module.params["bucket"]),
            rule_id=module.params["name"],
            keep_previous_version_for=_duration(module, "keep_previous_for"),
            # An empty date is a date the new rule does not have
            keep_current_version_until=module.params["keep_current_until"] or None,
            keep_current_version_for=_duration(module, "keep_current_for"),
            abort_incomplete_multipart_uploads_after=_duration(
                module, "abort_uploads_after"
            ),
            prefix=module.params["prefix"],
        )
        if attr.keep_current_version_until:
            if (
                LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
                and module.params["context"]
            ):
                res = blade.post_lifecycle_rules(
                    rule=attr,
                    confirm_date=True,
                    context_names=[module.params["context"]],
                )
            else:
                res = blade.post_lifecycle_rules(rule=attr, confirm_date=True)
        else:
            if (
                LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
                and module.params["context"]
            ):
                res = blade.post_lifecycle_rules(
                    rule=attr, context_names=[module.params["context"]]
                )
            else:
                res = blade.post_lifecycle_rules(rule=attr)
        if res.status_code != 200:
            module.fail_json(
                msg="Failed to create lifecycle rule {0} for bucket {1}. Error: {2}".format(
                    module.params["name"],
                    module.params["bucket"],
                    get_error_message(res),
                )
            )
        if not module.params["enabled"]:
            attr = LifecycleRulePatch(enabled=module.params["enabled"])
            if (
                LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
                and module.params["context"]
            ):
                res = blade.patch_lifecycle_rules(
                    names=[module.params["bucket"] + "/" + module.params["name"]],
                    lifecycle=attr,
                    context_names=[module.params["context"]],
                )
            else:
                res = blade.patch_lifecycle_rules(
                    names=[module.params["bucket"] + "/" + module.params["name"]],
                    lifecycle=attr,
                )
            if res.status_code != 200:
                module.warn(
                    "Lifecycle Rule {0} did not enable correctly. "
                    "Please chack your FlashBlade".format(module.params["name"])
                )
    module.exit_json(changed=changed)


def update_rule(module, blade, rule):
    """Update snapshot policy"""
    changed = False
    api_version = get_rest_api_version(blade)
    current_rule = {
        "prefix": rule.prefix,
        "abort_incomplete_multipart_uploads_after": rule.abort_incomplete_multipart_uploads_after,
        "keep_current_version_for": rule.keep_current_version_for,
        "keep_previous_version_for": rule.keep_previous_version_for,
        "keep_current_version_until": rule.keep_current_version_until,
        "enabled": rule.enabled,
    }
    # An empty prefix removes the prefix of the rule and asks nothing of a
    # rule that has none
    if module.params["prefix"] or (
        module.params["prefix"] is not None and current_rule["prefix"]
    ):
        prefix = module.params["prefix"]
    else:
        prefix = current_rule["prefix"]
    keep_previous_for = _wanted_duration(
        module, "keep_previous_for", current_rule["keep_previous_version_for"]
    )
    keep_current_for = _wanted_duration(
        module, "keep_current_for", current_rule["keep_current_version_for"]
    )
    abort_uploads_after = _wanted_duration(
        module,
        "abort_uploads_after",
        current_rule["abort_incomplete_multipart_uploads_after"],
    )
    if module.params["keep_current_until"]:
        keep_current_until = module.params["keep_current_until"]
    elif (
        module.params["keep_current_until"] == ""
        and current_rule["keep_current_version_until"]
    ):
        # An empty date removes the date of the rule and asks nothing of a
        # rule that has none
        keep_current_until = 0
    else:
        keep_current_until = current_rule["keep_current_version_until"]
    # The array holds a duration or a date for current versions, never both,
    # so the one the task sets removes the one the rule has
    if module.params["keep_current_until"] and keep_current_for:
        keep_current_for = 0
    if module.params["keep_current_for"] and keep_current_until:
        keep_current_until = 0
    new_rule = {
        "prefix": prefix,
        "abort_incomplete_multipart_uploads_after": abort_uploads_after,
        "keep_current_version_for": keep_current_for,
        "keep_previous_version_for": keep_previous_for,
        "keep_current_version_until": keep_current_until,
        "enabled": module.params["enabled"],
    }
    if current_rule != new_rule:
        changed = True
        if not (
            new_rule["keep_previous_version_for"]
            or new_rule["keep_current_version_for"]
            or new_rule["keep_current_version_until"]
            or new_rule["abort_incomplete_multipart_uploads_after"]
        ):
            # The array refuses a rule that has none of them
            module.fail_json(
                msg="Lifecycle rule {0} for bucket {1} would be left without a "
                "duration and without a date. A rule needs at least one of "
                "them, delete the rule with state=absent instead.".format(
                    module.params["name"], module.params["bucket"]
                )
            )
        if not module.check_mode:
            attr = LifecycleRulePatch(
                keep_previous_version_for=new_rule["keep_previous_version_for"],
                keep_current_version_for=new_rule["keep_current_version_for"],
                keep_current_version_until=new_rule["keep_current_version_until"],
                abort_incomplete_multipart_uploads_after=new_rule[
                    "abort_incomplete_multipart_uploads_after"
                ],
                prefix=new_rule["prefix"],
                enabled=new_rule["enabled"],
            )
            if attr.keep_current_version_until:
                if (
                    LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
                    and module.params["context"]
                ):
                    res = blade.patch_lifecycle_rules(
                        names=[module.params["bucket"] + "/" + module.params["name"]],
                        lifecycle=attr,
                        confirm_date=True,
                        context_names=[module.params["context"]],
                    )
                else:
                    res = blade.patch_lifecycle_rules(
                        names=[module.params["bucket"] + "/" + module.params["name"]],
                        lifecycle=attr,
                        confirm_date=True,
                    )
            else:
                if (
                    LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
                    and module.params["context"]
                ):
                    res = blade.patch_lifecycle_rules(
                        names=[module.params["bucket"] + "/" + module.params["name"]],
                        lifecycle=attr,
                        context_names=[module.params["context"]],
                    )
                else:
                    res = blade.patch_lifecycle_rules(
                        names=[module.params["bucket"] + "/" + module.params["name"]],
                        lifecycle=attr,
                    )
            if res.status_code != 200:
                module.fail_json(
                    msg="Failed to update lifecycle rule {0} for bucket {1}. Error: {2}".format(
                        module.params["name"],
                        module.params["bucket"],
                        get_error_message(res),
                    )
                )
    module.exit_json(changed=changed)


def main():
    argument_spec = purefb_argument_spec()
    argument_spec.update(
        dict(
            state=dict(type="str", default="present", choices=["absent", "present"]),
            enabled=dict(type="bool", default=True),
            bucket=dict(type="str", required=True),
            name=dict(type="str", required=True),
            prefix=dict(
                type="str",
            ),
            keep_previous_for=dict(type="str", aliases=["keep_for"]),
            keep_current_for=dict(type="str"),
            keep_current_until=dict(type="str"),
            abort_uploads_after=dict(type="str"),
            context=dict(type="str", default=""),
        )
    )

    mutually_exclusive = [["keep_current_for", "keep_current_until"]]

    module = AnsibleModule(
        argument_spec, mutually_exclusive=mutually_exclusive, supports_check_mode=True
    )

    if not HAS_PYPURECLIENT:
        module.fail_json(msg="py-pure-client sdk is required for this module")

    state = module.params["state"]
    # No bucket has a name that is empty or holds a comma, * or a control
    # character, and no rule has one that is empty or holds a comma or a
    # control character: with state absent such a rule is absent, which is
    # settled before the array is contacted. Any other state is left alone.
    absent_unless_one_object_name(module, ["bucket"])
    _absent_unless_rule_name(module)
    absent_unless_one_object_name(module, _bucket_parts(module))
    if state == "absent":
        # The rule is read and deleted as bucket/name, so the blanks around
        # its name, which the array ignores around a name, are left out
        module.params["name"] = module.params["name"].strip()
    # A task is about one rule of one bucket
    _check_one_name(module, "bucket", "bucket")
    _check_one_name(module, "name", "lifecycle rule")
    if state == "present":
        # A rule is deleted whatever the options of its settings hold, so
        # they are checked only for a rule that is created or changed
        for option in DURATIONS:
            _check_duration(module, option)

    blade = get_system(module)
    api_version = get_rest_api_version(blade)
    # Below the REST version of the context no request carries it, so a
    # context that names another array fails the task here, for every state
    # and before anything is read or written.
    fail_if_context_without_fleet(module, blade, api_version, CONTEXT_API_VERSION)
    if (
        LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
        and not module.params["context"]
    ):
        # If no context is provided set the context to the local array name
        fleet_res = blade.get_fleets()
        if fleet_res.status_code == 200 and list(fleet_res.items):
            module.params["context"] = local_array_name(module, blade)

    bucket = _get_bucket(module, blade, api_version)
    if not bucket:
        if state == "absent":
            # Nothing is deleted from a bucket the array reports as not
            # existing. The array gives the same answer for a bucket the
            # identity is not shown, so a realm that is not shown is ruled
            # out first. Where there is no realm to read the two cannot be
            # told apart, and the message passes on what the array said
            _check_realm_is_shown(module, blade, api_version)
            module.exit_json(
                changed=False,
                msg="The array reports that bucket {0} does not exist, so "
                "lifecycle rule {1} is taken as absent.".format(
                    module.params["bucket"], module.params["name"]
                ),
            )
        module.fail_json(
            msg="Specified bucket {0} does not exist".format(module.params["bucket"])
        )
    # The array finds a bucket whatever the letter case of the name, but it
    # changes a rule only under the stored spelling of the bucket name, so
    # every later request and message uses the name the array returned
    module.params["bucket"] = bucket.name
    if state == "present" and getattr(bucket, "destroyed", False):
        # The array hides the rules of a destroyed bucket and refuses new ones
        module.fail_json(
            msg="Specified bucket {0} is destroyed. A lifecycle rule cannot be "
            "created or changed until the bucket is recovered.".format(
                module.params["bucket"]
            )
        )
    if state == "present" and module.params["keep_current_until"]:
        module.params["keep_current_until"] = _convert_date_to_epoch(module)
    rule = _get_rule(module, blade, api_version)

    if rule and state == "present":
        update_rule(module, blade, rule)
    elif state == "present" and not rule:
        create_rule(module, blade)
    elif state == "absent" and rule:
        delete_rule(module, blade, rule)

    module.exit_json(changed=False)


if __name__ == "__main__":
    main()
