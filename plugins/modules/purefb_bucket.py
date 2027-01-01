#!/usr/bin/python
# -*- coding: utf-8 -*-

# (c) 2017, Simon Dodsley (simon@everpuredata.com)
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function

__metaclass__ = type


ANSIBLE_METADATA = {
    "metadata_version": "1.1",
    "status": ["preview"],
    "supported_by": "community",
}


DOCUMENTATION = """
---
module: purefb_bucket
version_added: "1.0.0"
short_description:  Manage Object Store Buckets on a  Everpure FlashBlade.
description:
    - This module managess object store (s3) buckets on Everpure FlashBlade.
    - A bucket is created with one request and is given its versioning, its
      object lock and retention settings, its public access settings and its
      eradication mode with requests of their own. When the array refuses one
      of them, the task fails and removes the bucket it has just created, so
      that no bucket is left without the settings it was asked for. A bucket
      that existed before the task is never removed that way.
    - The new bucket is destroyed and eradicated under the name the task
      created it with. When the array refuses to destroy it, or to eradicate
      it, the bucket is left, or recovered, as it was created, and the failure
      says so.
author: Everpure Ansible Team (@sdodsley) <pure-ansible-team@everpuredata.com>
options:
  name:
    description:
      - Bucket Name.
      - A task manages one bucket. A name with a C(*) or a comma, which the
        array reads as a pattern or as a list of names, is refused.
      - No bucket has such a name or an empty one, so I(state=absent)
        reports no change for it, with a warning, and removes nothing.
      - A bucket in a realm is named C(realm::bucket) and belongs to an
        account of the same realm, so I(account) carries the same realm
        prefix.
      - The realm is never taken from I(account) or from the identity that
        runs the task. A realm-scoped administrator must use the
        realm-qualified name; a bare name is not placed in, or resolved to,
        the administrator's realm.
    required: true
    type: str
  account:
    description:
      - Object Store Account for Bucket.
      - A bucket belongs to one account. An account name with a C(*) or a
        comma, which the array reads as a pattern or as a list of names, is
        refused.
      - An account in a realm is named C(realm::account).
      - Blanks around the account name are not part of it. A bucket is
        created in, and found in, the account of the name without them.
      - The task fails, and nothing is changed, when I(name) and I(account)
        are not in the same realm or when the bucket exists and belongs to
        another account. With I(state=absent) the bucket of the task is not
        there in both cases, see I(state).
      - An account that does not exist fails the task, except with
        I(state=absent), which then reports no change. See I(state).
      - With I(state=absent) an account name that is empty or holds a C(*)
        or a comma is the name of no account. The task reports no change,
        with a warning, and removes nothing.
    required: true
    type: str
  versioning:
    description:
      - State of S3 bucket versioning
      - If not specified, the current versioning state of the bucket is
        left unchanged
      - S3 versioning cannot be removed once enabled, so I(absent) on an
        already versioned bucket suspends versioning rather than removing it
    required: false
    type: str
    choices: [ "enabled", "suspended", "absent" ]
  state:
    description:
      - Create, delete or modifies a bucket.
      - C(absent) reports no change, with a message, when the array says
        that the object store account does not exist, which is also its
        answer when the realm of the account does not exist.
      - C(absent) reports no change, with a message, and removes nothing
        when I(name) and I(account) are not in the same realm and when the
        bucket of that name belongs to another account. The bucket of the
        account the task names is not there.
      - C(absent) does not use the options that describe a bucket and does
        not check them.
      - With names in a realm that the identity of the task is not shown,
        C(absent) fails the task.
      - The array gives a realm-scoped administrator the same answer for an
        account outside of any realm, so for such an administrator the
        module cannot tell an account it is not shown from one that does
        not exist.
    required: false
    default: present
    type: str
    choices: [ "present", "absent" ]
  eradicate:
    description:
      - Define whether to eradicate the bucket on delete or leave in trash.
    required: false
    type: bool
    default: false
  mode:
    description:
      - The type of bucket to be created. Also referred to a VSO Mode.
      - I(multi-site-writable) type can only be used after feature is
        enabled by Pure Technical Support
    type: str
    choices: [ "classic", "multi-site-writable" ]
    version_added: '1.10.0'
  quota:
    description:
      - The effective quota limit applied against the size of the bucket.
      - User byte quota in B, K, M, G, T or P units.
      - Range must be between 1 byte and 9.22 exabytes.
      - Setting to 0 will allow the bucket size to be unlimited.
      - A size is a whole number followed directly by one unit letter, in
        either letter case, for example C(500B), C(10G) or C(10g). The units
        are multiples of 1024, so C(1K) is 1024 bytes.
      - An unlimited bucket is asked for with C(0) alone, without a unit.
      - Any other text fails the task before the array is contacted. That
        includes a number without a unit (C(10)), a unit of two letters
        (C(10GB)), a decimal number (C(1.5G)) and a blank anywhere in the
        value (C(10 G)).
      - With I(state=absent) the quota is not used and is not checked.
      - If not provided when the bucket is created, the default bucket quota
        of the object store account is used.
    type: str
    version_added: '1.12.0'
  hard_limit:
    description:
     - Whether the I(quota) value is enforced or not.
     - If not provided when the bucket is created, the default bucket hard
       limit setting of the object store account is used.
     - The array refuses a hard limit on a bucket whose quota is unlimited.
       C(true) therefore needs I(quota) in the same task on a bucket that
       exists without a quota, and for a new bucket in an object store
       account that has no default bucket quota. Without it the task fails
       before anything is changed or created, in check mode too.
    type: bool
    version_added: '1.12.0'
  retention_lock:
    description:
     - Set retention lock level for the bucket
     - Once set to I(ratcheted) can only be lowered by Pure Technical Services
    type: str
    choices: [ "ratcheted", "unlocked" ]
    default: unlocked
    version_added: '1.12.0'
  retention_mode:
    description:
     - The retention mode used to apply locks on new objects if none is specified by the S3 client
     - I(safemode) is available if global Per-Bucket Safemode config is enabled
     - Use "" to clear
     - Once set to I(compliance) this can only be changed by contacting Pure Technical Services
     - The array takes a default retention mode and a default retention
       period only together. A task that would leave the bucket with one of
       them and without the other, see I(default_retention), fails before
       anything is created or changed.
    type: str
    choices: [ "compliance", "governance", "safemode", "" ]
    version_added: '1.12.0'
  object_lock_enabled:
    description:
     - If set to true, then S3 APIs relating to object lock may be used
    type: bool
    default: false
    version_added: '1.12.0'
  freeze_locked_objects:
    description:
     - If set to true, a locked object will be read-only and no new versions of
       the object may be created due to modifications
     - After enabling, can be disabled only by contacting Pure Technical Services
     - The array rejects I(freeze_locked_objects=true) together with
       I(versioning=enabled) as an invalid combination
    type: bool
    default: false
    version_added: '1.12.0'
  default_retention:
    description:
     - The retention period, in days, used to apply locks on new objects if
       none is specified by the S3 client
     - Valid values between 1 and 365000, given as a number of days
       (a trailing C(d) is accepted, for example C(7d))
     - Use "" to clear
     - On an existing bucket this is compared with the current value and
       changed when it differs. On a I(ratcheted) bucket it can only be raised.
     - The array takes a default retention period and a default retention
       mode only together. A new bucket needs I(retention_mode) in the same
       task, and a bucket that exists needs it unless it already has a mode.
       To clear the period of a bucket that has a mode, clear both. A task
       that would leave the bucket with one of them and without the other
       fails before anything is created or changed.
     - Check mode fails the same way for a bucket that exists. For a bucket
       that does not exist it reports the change with a warning, because
       the bucket can be one that an earlier task of the play creates.
    type: str
    version_added: '1.12.0'
  block_new_public_policies:
    description:
    - If set to true, adding bucket policies that grant public access to a bucket is not allowed.
    - A bucket that is created with this option and I(block_public_access)
      both set to C(false) is made public. It is given a bucket access
      policy with a rule that allows C(s3:GetObject) to everyone.
    - The array refuses that rule while the object store account has its own
      I(block_new_public_policies) set to C(true). Such a task fails before
      the bucket is created. Lift the setting of the account first, for
      example with M(everpure.flashblade.purefb_s3acc).
    - While the object store account has its own I(block_public_access) set
      to C(true), such a bucket can be read by the authorized users of the
      account only.
    - The rule is added only when the bucket is created. On a bucket that
      exists only the two settings are changed. Its rules are managed with
      M(everpure.flashblade.purefb_bucket_access).
    - A bucket that exists without a public rule therefore stays not public.
      A task that sets both options to C(false) on such a bucket changes the
      two settings where they differ and says in C(msg) that the bucket is
      not public.
    type: bool
    version_added: '1.15.0'
  block_public_access:
    description:
    - If set to true, access to a bucket with a public policy is restricted to only authenticated
      users within the account that bucket belongs to.
    type: bool
    version_added: '1.15.0'
  eradication_mode:
    description:
    - The eradication mode of the bucket.
    - This is the only per-bucket eradication setting the REST API accepts.
    - Switching to I(retention-based) requires object lock on the bucket and is one-way; the array
      refuses to change the mode back to I(permission-based).
    type: str
    choices: [ "permission-based", "retention-based" ]
    version_added: '1.17.0'
  manual_eradication:
    description:
    - Not settable per bucket. A bucket inherits its manual eradication status
      from the array-wide eradication config (REST C(PATCH /arrays)
      I(eradication_config.manual_eradication), CLI
      C(purearray eradication-config setattr)); the REST API rejects the
      field on a bucket and this module fails when it is set with
      I(state=present).
    - The inherited value is reported by M(everpure.flashblade.purefb_info)
      under I(buckets.<name>.eradication_config).
    type: bool
    version_added: '1.17.0'
  eradication_delay:
    description:
    - Not settable per bucket. A bucket inherits its eradication delay from
      the array-wide eradication config (REST C(PATCH /arrays)
      I(eradication_config.eradication_delay), CLI
      C(purearray eradication-config setattr)); the REST API rejects the
      field on a bucket and this module fails when it is set with
      I(state=present).
    - The inherited value is reported by M(everpure.flashblade.purefb_info)
      under I(buckets.<name>.eradication_config).
    type: int
    version_added: '1.17.0'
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

EXAMPLES = """
- name: Create new bucket named foo in account bar
  everpure.flashblade.purefb_bucket:
    name: foo
    quota: 10G
    hard_limit: false
    account: bar
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Create new bucket named foo in account bar of realm tenant1
  everpure.flashblade.purefb_bucket:
    name: tenant1::foo
    account: tenant1::bar
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Update bucket foo in account bar with new quota
  everpure.flashblade.purefb_bucket:
    name: foo
    quota: 500B
    hard_limit: true
    account: bar
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Remove quota limits from bucket named foo in account bar
  everpure.flashblade.purefb_bucket:
    name: foo
    quota: 0
    account: bar
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Delete bucket named foo in account bar
  everpure.flashblade.purefb_bucket:
    name: foo
    account: bar
    state: absent
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Change bucket versioning state
  everpure.flashblade.purefb_bucket:
    name: foo
    account: bar
    versioning: enabled
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Recover deleted bucket named foo in account bar
  everpure.flashblade.purefb_bucket:
    name: foo
    account: bar
    state: present
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Eradicate bucket named foo in account bar
  everpure.flashblade.purefb_bucket:
    name: foo
    account: bar
    state: absent
    eradicate: true
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641
"""

RETURN = """
"""

HAS_PYPURECLIENT = True
try:
    from pypureclient.flashblade import (
        BucketPost,
        ReferenceWritable,
        BucketPatch,
        BucketEradicationConfig,
        ObjectLockConfigRequestBody,
        PublicAccessConfig,
        BucketAccessPolicyPost,
        BucketAccessPolicyRulePost,
        BucketAccessPolicyRulePrincipal,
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
    fail_if_context_without_fleet,
    get_error_message,
    get_rest_api_version,
    human_to_bytes,
    local_array_name,
    one_object_name,
    same_object_name,
)

MS_PER_DAY = 86400000
VSO_VERSION = "2.5"
QUOTA_VERSION = "2.8"
MODE_VERSION = "2.12"
WORM_VERSION = "2.13"
CONTEXT_API_VERSION = "2.17"
MAX_QUOTA = 9223372036854775807
QUOTA_UNITS = ("B", "K", "M", "G", "T", "P")
# Realms arrived with REST 2.19; their read takes a fleet context from 2.24.
REALM_API_VERSION = "2.19"
REALM_CONTEXT_API_VERSION = "2.24"
# The public_status the array reports for a bucket without a public rule,
# whatever its own blocks and those of its account are set to.
NOT_PUBLIC = "bucket-and-objects-not-public"
# What is left of a default retention period and a default retention mode
# when only one of them is there, and the option that sets the other.
RETENTION_PAIR = {
    True: ("default_retention", "retention_mode"),
    False: ("retention_mode", "default_retention"),
}


def _context_kwargs(module, api_version):
    """Return context_names kwargs when a fleet context applies, else {}"""
    if (
        LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
        and module.params["context"]
    ):
        return {"context_names": [module.params["context"]]}
    return {}


def _eradication_mode_patch(mode):
    """Build the PATCH /buckets body that sets eradication_mode.

    eradication_mode is the only writable field of a bucket's
    eradication_config. eradication_delay and manual_eradication are
    read-only on a bucket (the array answers "Invalid body parameter" when
    they are sent) and are inherited from the array-wide eradication config.
    """
    return BucketPatch(
        eradication_config=BucketEradicationConfig(eradication_mode=mode)
    )


def _read_retention(value):
    """Read default_retention (days, optional trailing d; "" clears).

    Returns the milliseconds and None, or None and what to say of a value
    that is no number of days.
    """
    if value is None:
        return 0, None
    text = str(value).strip().lower()
    if text == "":
        return 0, None
    if text.endswith("d"):
        text = text[:-1]
    try:
        days = int(text)
    except ValueError:
        return None, (
            'default_retention must be a number of days (1-365000) or "" '
            "to clear, got {0}".format(value)
        )
    if not 1 <= days <= 365000:
        return None, "default_retention must be between 1 and 365000 days"
    return days * MS_PER_DAY, None


def _retention_to_ms(module, value):
    """Convert default_retention (days, optional trailing d; "" clears) to ms"""
    milliseconds, error = _read_retention(value)
    if error:
        module.fail_json(msg=error)
    return milliseconds


def _object_lock_plan(module, bucket_detail):
    """Work out the object_lock_config fields that differ from the request.

    Returns the fields to change, the warnings for the settings the array
    does not allow to be lowered and, for a default_retention that is no
    number of days, what to say of it. Nothing is said or changed here.
    """
    current = getattr(bucket_detail, "object_lock_config", None)
    cur_enabled = bool(getattr(current, "enabled", False))
    cur_freeze = bool(getattr(current, "freeze_locked_objects", False))
    cur_mode = getattr(current, "default_retention_mode", None) or ""
    cur_retention = getattr(current, "default_retention", None) or 0
    ratcheted = getattr(bucket_detail, "retention_lock", None) == "ratcheted"
    changes = {}
    warnings = []
    if module.params["object_lock_enabled"] and not cur_enabled:
        changes["enabled"] = True
    elif not module.params["object_lock_enabled"] and cur_enabled:
        warnings.append("Object lock cannot be disabled.")
    if module.params["freeze_locked_objects"] and not cur_freeze:
        changes["freeze_locked_objects"] = True
    elif not module.params["freeze_locked_objects"] and cur_freeze:
        warnings.append("Freeze locked objects cannot be disabled.")
    if (
        module.params["retention_mode"] is not None
        and module.params["retention_mode"] != cur_mode
    ):
        if ratcheted and cur_mode == "compliance":
            warnings.append(
                "Changing retention_mode can only be performed by Pure Technical Support."
            )
        else:
            changes["default_retention_mode"] = module.params["retention_mode"]
    if module.params["default_retention"] is not None:
        new_retention, error = _read_retention(module.params["default_retention"])
        if error:
            return changes, warnings, error
        if new_retention != cur_retention:
            if ratcheted and new_retention < cur_retention:
                warnings.append(
                    "Default retention can only be reduced by Pure Technical Support."
                )
            else:
                changes["default_retention"] = (
                    str(new_retention) if new_retention else ""
                )
    return changes, warnings, None


def _object_lock_changes(module, bucket_detail):
    """Return the object_lock_config fields that differ from the request.

    Only the requested fields that differ are returned, so the PATCH is
    minimal and a repeat run finds nothing to change. Settings the array
    does not allow to be lowered are reported with a warning instead.
    """
    changes, warnings, error = _object_lock_plan(module, bucket_detail)
    for warning in warnings:
        module.warn(warning)
    if error:
        module.fail_json(msg=error)
    return changes


def _check_retention_pair(module, mode, retention, new):
    """Fail when a bucket would have a default retention period or a default
    retention mode, and not both.

    The array takes the two only together. It refuses a request that leaves
    a bucket with one of them and without the other, whichever of the two
    the request holds, and that request follows the one that creates a new
    bucket. mode and retention are what the bucket would have after the
    task, each empty or 0 when it would have none, and new says whether the
    bucket is created by the task. The task is refused before anything is
    created or changed.

    Check mode fails the same way for a bucket that exists. A bucket that
    does not exist can be one that an earlier task of the play creates,
    which check mode did not create either, and on a bucket that has the
    other of the two the task is a change the array takes. So check mode
    goes on for a bucket that does not exist and reports the change with a
    warning.
    """
    if bool(mode) == bool(retention):
        return
    given, missing = RETENTION_PAIR[bool(retention)]
    if new:
        reason = (
            "Bucket {0} cannot be created with {1} and without {2}: the "
            "array takes a default retention period and a default retention "
            "mode only together.".format(module.params["name"], given, missing)
        )
        if module.check_mode:
            module.warn(
                "{0} A real run fails unless an earlier task has created the "
                "bucket with {1} set.".format(reason, missing)
            )
            return
        module.fail_json(
            msg="{0} Set {1} as well. Nothing was created.".format(reason, missing)
        )
    module.fail_json(
        msg="Bucket {0} would be left with {1} and without {2}: the array "
        "takes a default retention period and a default retention mode only "
        'together. Set both, or clear both with "". Nothing was '
        "changed.".format(module.params["name"], given, missing)
    )


def _check_kept_retention_pair(module, bucket):
    """Fail when a change would leave a bucket with a default retention
    period or a default retention mode, and not both.

    What the bucket would have is what it has, with the changes of its
    object lock settings the task makes. A task that gives neither option
    changes neither and is never refused here, and a default_retention that
    is no number of days is left to be said where the settings are changed.
    """
    if (
        module.params["retention_mode"] is None
        and module.params["default_retention"] is None
    ):
        return
    changes, _warnings, error = _object_lock_plan(module, bucket)
    if error:
        return
    current = getattr(bucket, "object_lock_config", None)
    _check_retention_pair(
        module,
        changes.get(
            "default_retention_mode",
            getattr(current, "default_retention_mode", None) or "",
        ),
        changes.get(
            "default_retention", getattr(current, "default_retention", None) or 0
        ),
        False,
    )


def _realm_of(name):
    """Return the realm of a realm::name name, empty for an array-level name"""
    # the array ignores blanks around a name
    return name.rpartition("::")[0].strip()


def _name_parts(module):
    """Return the parts of name and account, each under a label of its own.

    A name in a realm is realm::name. No bucket and no account has a name
    with an empty part, such as realm1:: or ::foo, and such a value is not
    empty as a whole, so the parts are what a removing task is checked by.
    Of the realms of a value the first that cannot be the name of a realm
    is returned.
    """
    parts = {}
    for option in ("name", "account"):
        pieces = module.params[option].split("::")
        realms = pieces[:-1]
        if realms:
            no_realm = [realm for realm in realms if one_object_name(realm) is None]
            parts["realm of " + option] = (no_realm or realms)[0]
        parts[option] = pieces[-1]
    return parts


def _nothing_to_remove(module, msg):
    """End the task for a bucket that cannot be the bucket the task names.

    With state absent the bucket of the task is not there, which is no
    change and removes nothing. Any other state fails with the reason.
    """
    if module.params["state"] == "absent":
        module.exit_json(changed=False, msg=msg + " Nothing was removed.")
    else:
        module.fail_json(msg=msg)


def _check_one_name(module):
    """Fail when name or account is a list of names or a pattern.

    The array reads a comma as the separator of a list of names. A read
    answers with every bucket of the list, but a bucket is changed,
    destroyed, recovered and eradicated one name at a time, so such a task
    can only fail and is refused before the array is asked.

    The array reads * in a name as a pattern, and a read answers with every
    bucket whose name matches it. A bucket found that way is not the bucket
    of the given name, in the realm that name is in, which is what the
    checks of the realm and of the account rely on, so a pattern is refused
    before the array is asked as well.

    The account is named the same way. A read of an account name that is a
    pattern, or that has a comma at either end, answers with the one account
    it stands for, and the bucket of that account would be changed or
    recovered although the task does not name the account. Such an account
    name is refused before the array is asked as well.

    A task with state absent never gets here with such a name: main() has
    ended it without a change, because no bucket and no account has that
    name.
    """
    name = module.params["name"]
    if "," in name:
        module.fail_json(
            msg="Bucket {0} is a list of names: a comma separates names, and a "
            "task manages one bucket.".format(name)
        )
    if "*" in name:
        module.fail_json(
            msg="Bucket {0} is a pattern: the array reads * as any characters, "
            "and a task manages one bucket.".format(name)
        )
    account = module.params["account"]
    if "," in account:
        module.fail_json(
            msg="Object Store Account {0} is a list of names: a comma separates "
            "names, and a bucket belongs to one account.".format(account)
        )
    if "*" in account:
        module.fail_json(
            msg="Object Store Account {0} is a pattern: the array reads * as any "
            "characters, and a bucket belongs to one account.".format(account)
        )


def _check_same_realm(module):
    """End the task unless the bucket and its account are named in the same
    realm.

    A bucket belongs to an account of its own realm, so both names carry the
    same realm prefix or neither does. The array refuses to create any other
    pair, and a bucket found under such a name is a namesake that cannot
    belong to the account, so the pair is refused before anything is read or
    written. With state absent no such bucket can be there, which is no
    change.
    """
    name = module.params["name"]
    account = module.params["account"]
    realm = _realm_of(account)
    # the array matches names without regard to case
    if _realm_of(name).lower() == realm.lower():
        return
    if realm:
        hint = "A bucket of this account is named {0}::<bucket>".format(realm)
    else:
        hint = (
            "A bucket in realm {0} needs an account of that realm, named "
            "{0}::<account>".format(_realm_of(name))
        )
    _nothing_to_remove(
        module,
        "Bucket {0} cannot belong to Object Store Account {1}: a bucket "
        "and its account must be in the same realm. {2}.".format(name, account, hint),
    )


def _check_quota(module):
    """Fail when quota is not a size the module can read.

    A quota is 0, for an unlimited bucket, or a whole number followed by one
    of the units B, K, M, G, T and P, in either letter case. That is every
    text human_to_bytes converts to a number of bytes. Any other text, such
    as a number without a unit, a unit of two letters or a decimal number,
    is converted to 0. It is not taken for 0, which would remove the quota
    of an existing bucket, but refused before the array is asked, so check
    mode and a real run agree. The text is shown in quotes, so that a blank
    in it can be seen.

    Only state present uses the quota. With state absent it plays no part,
    so it is not read and cannot fail the removal of a bucket.
    """
    quota = module.params["quota"]
    if module.params["state"] != "present" or not quota or quota == "0":
        return
    if not (quota[:-1].isdecimal() and quota[-1].upper() in QUOTA_UNITS):
        module.fail_json(
            msg='Quota "{0}" is not a size. Use a whole number followed '
            "directly by one unit letter (B, K, M, G, T or P), for example "
            "500B, 10G or 2T, or 0 for an unlimited bucket.".format(quota)
        )
    if human_to_bytes(quota) > MAX_QUOTA:
        module.fail_json(msg="Quota must not exceed 9.22 exabytes")


def _check_hard_limit(module, bucket):
    """Fail when a hard limit is asked for on a bucket that stays unlimited.

    The array refuses a hard limit while the quota of a bucket is unlimited.
    A task that gives hard_limit as true and no quota leaves the quota of
    the bucket as it is, so on a bucket without a quota it asks for what the
    array refuses. The bucket has been read, so the task is refused before
    anything is changed, and check mode and a real run agree.

    A quota of 0 asks for an unlimited bucket, which switches the hard limit
    off whatever hard_limit says, so such a task is not refused here.
    """
    if (
        module.params["hard_limit"]
        and not module.params["quota"]
        and not getattr(bucket, "quota_limit", None)
    ):
        module.fail_json(
            msg="Bucket {0} cannot have hard_limit set to true while its quota "
            "is unlimited. Set quota as well, or set hard_limit to "
            "false.".format(module.params["name"])
        )


def _check_new_hard_limit(module, account, api_version):
    """Fail when a new bucket is asked for with a hard limit and no quota.

    A new bucket takes the limits the task leaves out from the bucket
    defaults of its object store account. With hard_limit true and no quota
    in the task it has a quota only when the account has a default bucket
    quota. Without one the array refuses to create the bucket, because a
    hard limit needs a quota. The account has been read, so the task is
    refused before the array is asked to create anything, and check mode and
    a real run agree.

    A quota of 0 asks for an unlimited bucket, which is created with the
    hard limit off whatever hard_limit says. Below the REST version of the
    quotas no limit is sent, and an account that is returned without its
    bucket defaults does not say what the new bucket would get: neither is
    refused here.
    """
    if LooseVersion(QUOTA_VERSION) > LooseVersion(api_version):
        return
    if not module.params["hard_limit"] or module.params["quota"]:
        return
    defaults = getattr(account, "bucket_defaults", None)
    if defaults is None or getattr(defaults, "quota_limit", None):
        return
    module.fail_json(
        msg="Bucket {0} cannot be created with hard_limit set to true while "
        "its quota is unlimited: Object Store Account {1} has no default "
        "bucket quota. Set quota as well, or set hard_limit to false.".format(
            module.params["name"], module.params["account"]
        )
    )


def _same_account(stored, asked, realm):
    """Return True when two names are one account of the realm of the task.

    realm is the realm the task names for the bucket and its account, in
    lower case, and is empty for a task at array level. The array matches
    names without regard to case or to blanks around them. A name with a
    realm prefix is an account of that realm, so it can only be the same
    account when that realm is the realm of the task. A bare name is the
    account of that name in the realm of the task. An account in a realm is
    therefore never taken for the account of the same name at array level or
    in another realm.
    """
    for name in (stored, asked):
        prefix = _realm_of(name).lower()
        if prefix and prefix != realm:
            return False
    return (
        stored.rpartition("::")[2].strip().lower()
        == asked.rpartition("::")[2].strip().lower()
    )


def _check_account(module, bucket, account):
    """End the task when the bucket that was found belongs to another account.

    A bucket is looked up by its name alone, which finds it whichever account
    the task names. A bucket of another account is not the bucket the task
    describes and is never modified, destroyed, recovered or eradicated. The
    task fails, except with state absent: the bucket of the account the task
    names is not there, which is no change.

    The name of the account decides. The task names the bucket and the
    account in one realm, the bucket was read under a name that is neither a
    pattern nor a list, and an account name is unique within a realm. So the
    bucket belongs to the account of the task when the account name it
    carries is, in that realm, the name of that account, as the task spells
    it or as the array returned it. A bucket that carries an account of
    another realm than the task names, and an account the array answered
    with from another realm, never match. The id the bucket carries for its
    account is not compared then, because it can differ from the id of the
    account of that name. The ids decide only for a bucket that carries no
    account name.
    """
    owner = getattr(bucket, "account", None)
    owner_id = getattr(owner, "id", None)
    owner_name = getattr(owner, "name", None)
    account_id = getattr(account, "id", None)
    if owner_name:
        realm = _realm_of(module.params["account"]).lower()
        asked = [module.params["account"], getattr(account, "name", None)]
        if not any(_same_account(owner_name, name, realm) for name in asked if name):
            _nothing_to_remove(
                module,
                "Bucket {0} belongs to Object Store Account {1}, not {2}.".format(
                    module.params["name"], owner_name, module.params["account"]
                ),
            )
    elif owner_id and account_id and owner_id != account_id:
        _nothing_to_remove(
            module,
            "Bucket {0} belongs to the Object Store Account with id {1}, "
            "not to {2}, whose id is {3}.".format(
                module.params["name"], owner_id, module.params["account"], account_id
            ),
        )


def _get_one(module, res, what, name):
    """Return the object a read by name answered with, or None when absent.

    Only the array's "does not exist" means absent. Any other refusal fails
    the task with the array's message, so it is never mistaken for a missing
    object. A name the array reads as a list of names answers with several
    objects; the task describes one, so it fails rather than act on the
    first of them. A context that names no array of the fleet is reported
    as that.
    """
    if res.status_code == 200:
        items = list(res.items)
        if len(items) > 1:
            module.fail_json(
                msg="{0} {1} matches {2} objects. The name of one {0} is "
                "needed.".format(what, name, len(items))
            )
        return items[0] if items else None
    error = get_error_message(res)
    if "does not exist" not in str(error).lower():
        module.fail_json(
            msg=context_not_in_fleet(res, module.params["context"])
            or "Failed to get {0} {1}. Error: {2}".format(what, name, error)
        )
    return None


def _check_realm_is_shown(module, blade, api_version):
    """Fail when the realm of the task is not shown to the identity of the task.

    The array answers "does not exist" for every account and bucket of a
    realm outside the scope of the identity, and lists such a realm as
    nothing. The account and its bucket may then exist, so the task cannot
    report that there is nothing to remove. A realm that does not exist has
    no account, and for that name the array says "does not exist" as well.
    """
    realm = _realm_of(module.params["account"])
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
                "the identity of this task.".format(module.params["name"], realm)
            )
        return
    error = get_error_message(res)
    if "does not exist" not in str(error).lower():
        module.fail_json(msg="Failed to get realm {0}. Error: {1}".format(realm, error))


def _asks_for_public_bucket(module, api_version):
    """Return True when the task asks for a public bucket.

    That is a task with both blocks of the bucket given as false, from the
    REST version that has them. Only such a task makes create_bucket add the
    rule for all principals.
    """
    return (
        LooseVersion(MODE_VERSION) <= LooseVersion(api_version)
        and module.params["block_new_public_policies"] is False
        and module.params["block_public_access"] is False
    )


def _not_public_result(module, bucket, api_version):
    """Return what an update adds to its result for a bucket that is not public.

    The rule that makes a bucket public is added only when the bucket is
    created. A bucket that exists is given no rule, so one that was created
    without it stays not public although the task asks for both blocks to be
    false. The array reports such a bucket with a public_status that no
    setting of the blocks changes, so the result says what the bucket is
    instead of leaving an unchanged task to be read as a public bucket.
    Nothing is read for it, and check mode and a real run say the same.
    """
    if (
        not _asks_for_public_bucket(module, api_version)
        or getattr(bucket, "public_status", None) != NOT_PUBLIC
    ):
        return {}
    return {
        "msg": "Bucket {0} is not public: the array reports its public_status "
        "as {1}. The bucket access policy rule that makes a bucket public is "
        "added only when the bucket is created. Add it with "
        "purefb_bucket_access.".format(module.params["name"], NOT_PUBLIC)
    }


def _check_public_bucket(module, account, api_version):
    """Fail when a new public bucket is asked for in an account that blocks it.

    A bucket created with both of its blocks lifted is made public with a
    bucket access policy rule for all principals. The array refuses that
    rule while the account blocks new public policies, but only after it
    has created the bucket, which would then have to be removed again. The
    account has been read, so the task is refused before anything is
    created, and check mode and a real run agree.
    """
    if not _asks_for_public_bucket(module, api_version):
        return
    config = getattr(account, "public_access_config", None)
    if getattr(config, "block_new_public_policies", None) is True:
        module.fail_json(
            msg="Bucket {0} is asked for as a public bucket, with "
            "block_new_public_policies and block_public_access both false, "
            "but Object Store Account {1} has block_new_public_policies set "
            "to true, so the array refuses the bucket access policy rule that "
            "makes the bucket public. Set block_new_public_policies to false "
            "on the account first. Nothing was created.".format(
                module.params["name"], module.params["account"]
            )
        )


def get_s3acc(module, blade):
    """Return Object Store Account or None"""
    res = blade.get_object_store_accounts(
        names=[module.params["account"]],
        **_context_kwargs(module, get_rest_api_version(blade))
    )
    return _get_one(module, res, "Object Store Account", module.params["account"])


def get_bucket(module, blade):
    """Return Bucket or None"""
    res = blade.get_buckets(
        names=[module.params["name"]],
        **_context_kwargs(module, get_rest_api_version(blade))
    )
    return _get_one(module, res, "Object Store Bucket", module.params["name"])


def _created_name(module, res):
    """Return the name under which the bucket this task has just created is
    removed again.

    That is the name the create was sent with. The array stores it without
    the blanks around it and answers the create with the bucket under its
    stored name, which is taken when it is the name of the task, letter
    case and blanks aside. An answer without a bucket, with several or with
    a bucket of any other name leaves the name of the task, so the bucket
    that is removed is never another one than the create was sent for.
    """
    try:
        items = list(res.items)
    except (AttributeError, TypeError):
        items = []
    name = getattr(items[0], "name", None) if len(items) == 1 else None
    if isinstance(name, str) and same_object_name(name, module.params["name"]):
        return name
    return module.params["name"]


def _fail_new_bucket(module, blade, api_version, name, msg):
    """Fail after removing the bucket this task has just created.

    The settings of a new bucket are sent with requests of their own, after
    the one that creates it. When the array refuses one of them the bucket
    is destroyed and eradicated again, under the name and with the context
    it was created with, so a failed task does not leave a bucket without
    the settings it was asked for. Only a bucket this task created gets
    here: a bucket that existed before the task is changed by update_bucket,
    which removes nothing.

    A bucket the array refuses to destroy is left as it is. A bucket it
    refuses to eradicate is recovered, so that it does not wait to be
    eradicated with whatever it holds and the next run finds the bucket as
    this one leaves it. The failure says what is left.
    """
    ctx = _context_kwargs(module, api_version)
    res = blade.patch_buckets(names=[name], bucket=BucketPatch(destroyed=True), **ctx)
    if res.status_code != 200:
        module.fail_json(
            changed=True,
            msg="{0} The new bucket could not be removed and is left without "
            "the settings the array refused. Error: {1}".format(
                msg, get_error_message(res)
            ),
        )
    res = blade.delete_buckets(names=[name], **ctx)
    if res.status_code != 200:
        error = get_error_message(res)
        res = blade.patch_buckets(
            names=[name], bucket=BucketPatch(destroyed=False), **ctx
        )
        if res.status_code != 200:
            module.fail_json(
                changed=True,
                msg="{0} The new bucket has been destroyed but could not be "
                "eradicated. Error: {1} It could not be recovered either. "
                "Error: {2}".format(msg, error, get_error_message(res)),
            )
        module.fail_json(
            changed=True,
            msg="{0} The new bucket could not be eradicated and is left "
            "without the settings the array refused. Error: {1}".format(msg, error),
        )
    module.fail_json(msg="{0} The new bucket has been removed.".format(msg))


def create_bucket(module, blade):
    """Create bucket

    Every request after the one that creates the bucket sets something the
    task asks of it. A refusal of one of them ends in _fail_new_bucket.
    """
    changed = True
    api_version = get_rest_api_version(blade)
    if LooseVersion(QUOTA_VERSION) <= LooseVersion(api_version):
        # A real run reads default_retention before it creates the bucket.
        # It is read here as well, so that check mode fails for a value
        # that a real run refuses instead of reporting a change. A new
        # bucket has no default retention period and no default retention
        # mode, so it gets what the task gives, which must be both or none:
        # a real run fails for one of the two, check mode warns.
        _check_retention_pair(
            module,
            module.params["retention_mode"],
            _retention_to_ms(module, module.params["default_retention"]),
            True,
        )
    # The array reads an account name without the blanks around it, but
    # takes the account of a new bucket as it is sent, so it is sent
    # without them.
    account = module.params["account"].strip()
    if not module.check_mode:
        if LooseVersion(VSO_VERSION) <= LooseVersion(api_version):
            if LooseVersion(QUOTA_VERSION) <= LooseVersion(api_version):
                # Only the limits the task asks for are sent. The array gives
                # a bucket created without them the bucket defaults of its
                # object store account, not the account's own quota.
                limits = {}
                if module.params["hard_limit"] is not None:
                    limits["hard_limit_enabled"] = module.params["hard_limit"]
                if module.params["quota"] == "0":
                    # 0 asks for an unlimited bucket, as it does on an update
                    limits["quota_limit"] = ""
                    limits["hard_limit_enabled"] = False
                elif module.params["quota"]:
                    limits["quota_limit"] = str(human_to_bytes(module.params["quota"]))
                if not module.params["retention_mode"]:
                    module.params["retention_mode"] = ""
                retention_ms = _retention_to_ms(
                    module, module.params["default_retention"]
                )
                module.params["default_retention"] = (
                    str(retention_ms) if retention_ms else ""
                )
                bucket = BucketPost(
                    account=ReferenceWritable(name=account),
                    bucket_type=module.params["mode"],
                    **limits
                )
            else:
                bucket = BucketPost(
                    account=ReferenceWritable(name=account),
                    bucket_type=module.params["mode"],
                )
            if (
                LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
                and module.params["context"]
            ):
                res = blade.post_buckets(
                    names=[module.params["name"]],
                    bucket=bucket,
                    context_names=[module.params["context"]],
                )
            else:
                res = blade.post_buckets(names=[module.params["name"]], bucket=bucket)
            if res.status_code != 200:
                module.fail_json(
                    msg="Object Store Bucket {0} creation failed. Error: {1}".format(
                        module.params["name"],
                        get_error_message(res),
                    )
                )
            created = _created_name(module, res)
            if module.params["versioning"] not in [None, "absent"]:
                if LooseVersion(QUOTA_VERSION) <= LooseVersion(api_version):
                    bucket = BucketPatch(
                        retention_lock=module.params["retention_lock"],
                        object_lock_config=ObjectLockConfigRequestBody(
                            default_retention_mode=module.params["retention_mode"],
                            enabled=module.params["object_lock_enabled"],
                            freeze_locked_objects=module.params[
                                "freeze_locked_objects"
                            ],
                            default_retention=module.params["default_retention"],
                        ),
                        versioning=module.params["versioning"],
                    )
                else:
                    bucket = BucketPatch(
                        retention_lock=module.params["retention_lock"],
                        versioning=module.params["versioning"],
                    )
            else:
                if LooseVersion(QUOTA_VERSION) <= LooseVersion(api_version):
                    bucket = BucketPatch(
                        retention_lock=module.params["retention_lock"],
                        object_lock_config=ObjectLockConfigRequestBody(
                            default_retention_mode=module.params["retention_mode"],
                            enabled=module.params["object_lock_enabled"],
                            freeze_locked_objects=module.params[
                                "freeze_locked_objects"
                            ],
                            default_retention=module.params["default_retention"],
                        ),
                        versioning=None,
                    )
                else:
                    bucket = BucketPatch(
                        retention_lock=module.params["retention_lock"],
                        versioning=None,
                    )

            if (
                LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
                and module.params["context"]
            ):
                res = blade.patch_buckets(
                    names=[module.params["name"]],
                    bucket=bucket,
                    context_names=[module.params["context"]],
                )
            else:
                res = blade.patch_buckets(names=[module.params["name"]], bucket=bucket)
            if res.status_code != 200:
                _fail_new_bucket(
                    module,
                    blade,
                    api_version,
                    created,
                    "Object Store Bucket {0} creation update failed. Error: {1}".format(
                        module.params["name"],
                        get_error_message(res),
                    ),
                )
        else:
            bucket = BucketPost(
                account=ReferenceWritable(name=account),
            )
            if (
                LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
                and module.params["context"]
            ):
                res = blade.post_buckets(
                    names=[module.params["name"]],
                    bucket=bucket,
                    context_names=[module.params["context"]],
                )
            else:
                res = blade.post_buckets(names=[module.params["name"]], bucket=bucket)
            if res.status_code != 200:
                module.fail_json(
                    msg="Object Store Bucket {0} creation failed. Error: {1}".format(
                        module.params["name"],
                        get_error_message(res),
                    )
                )
            created = _created_name(module, res)
            if module.params["versioning"] not in [None, "absent"]:
                if (
                    LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
                    and module.params["context"]
                ):
                    res = blade.patch_buckets(
                        names=[module.params["name"]],
                        bucket=BucketPatch(versioning=module.params["versioning"]),
                        context_names=[module.params["context"]],
                    )
                else:
                    res = blade.patch_buckets(
                        names=[module.params["name"]],
                        bucket=BucketPatch(versioning=module.params["versioning"]),
                    )
                if res.status_code != 200:
                    _fail_new_bucket(
                        module,
                        blade,
                        api_version,
                        created,
                        "Object Store Bucket {0} created but versioning state failed. Error: {1}".format(
                            module.params["name"], get_error_message(res)
                        ),
                    )
        if LooseVersion(MODE_VERSION) <= LooseVersion(api_version):
            ctx = _context_kwargs(module, api_version)
            block_policies = module.params["block_new_public_policies"]
            block_access = module.params["block_public_access"]
            if block_policies is not None or block_access is not None:
                # Only send what was asked for. Anything left unset keeps the
                # array default (public access blocked), so a bucket created
                # without these options is never made public here.
                pac = BucketPatch(
                    public_access_config=PublicAccessConfig(
                        block_new_public_policies=block_policies,
                        block_public_access=block_access,
                    )
                )
                res = blade.patch_buckets(
                    bucket=pac, names=[module.params["name"]], **ctx
                )
                if res.status_code != 200:
                    _fail_new_bucket(
                        module,
                        blade,
                        api_version,
                        created,
                        "Failed to set Public Access config for bucket {0}. "
                        "Error: {1}".format(
                            module.params["name"], get_error_message(res)
                        ),
                    )
            if block_policies is False and block_access is False:
                # Both blocks were explicitly lifted: the caller wants a public
                # bucket, which also needs a bucket access policy with a rule
                # granting s3:GetObject to all principals.
                policy = BucketAccessPolicyPost(
                    name=module.params["name"],
                )
                res = blade.post_buckets_bucket_access_policies(
                    bucket_names=[module.params["name"]], policy=policy, **ctx
                )
                if res.status_code != 200:
                    _fail_new_bucket(
                        module,
                        blade,
                        api_version,
                        created,
                        "Failed to set bucket access policy for bucket {0}. "
                        "Error: {1}".format(
                            module.params["name"], get_error_message(res)
                        ),
                    )
                rule = BucketAccessPolicyRulePost(
                    actions=["s3:GetObject"],
                    effect="allow",
                    principals=BucketAccessPolicyRulePrincipal(all=True),
                    resources=[module.params["name"] + "/*"],
                )
                res = blade.post_buckets_bucket_access_policies_rules(
                    bucket_names=[module.params["name"]],
                    rule=rule,
                    names=["default"],
                    **ctx
                )
                if res.status_code != 200:
                    _fail_new_bucket(
                        module,
                        blade,
                        api_version,
                        created,
                        "Failed to set bucket access policy rule for bucket {0}. "
                        "Error: {1}".format(
                            module.params["name"], get_error_message(res)
                        ),
                    )
        if (
            LooseVersion(WORM_VERSION) <= LooseVersion(api_version)
            and module.params["eradication_mode"]
        ):
            res = blade.patch_buckets(
                bucket=_eradication_mode_patch(module.params["eradication_mode"]),
                names=[module.params["name"]],
                **_context_kwargs(module, api_version)
            )
            if res.status_code != 200:
                _fail_new_bucket(
                    module,
                    blade,
                    api_version,
                    created,
                    "Failed to set Bucket Eradication config for bucket {0}. "
                    "Error: {1}".format(module.params["name"], get_error_message(res)),
                )
    module.exit_json(changed=changed)


def delete_bucket(module, blade, bucket):
    """Delete Bucket

    The bucket is destroyed, and eradicated, under the name the array
    returned for it, never under a name the array could read in another way.
    """
    changed = True
    api_version = get_rest_api_version(blade)
    if not module.check_mode:
        if (
            LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
            and module.params["context"]
        ):
            res = blade.patch_buckets(
                names=[bucket.name],
                bucket=BucketPatch(destroyed=True),
                context_names=[module.params["context"]],
            )
        else:
            res = blade.patch_buckets(
                names=[bucket.name], bucket=BucketPatch(destroyed=True)
            )
        if res.status_code != 200:
            module.fail_json(
                msg="Deletion for bucket {0} failed. "
                "Error: {1}".format(module.params["name"], get_error_message(res))
            )
        if module.params["eradicate"]:
            if (
                LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
                and module.params["context"]
            ):
                res = blade.delete_buckets(
                    names=[bucket.name],
                    context_names=[module.params["context"]],
                )
            else:
                res = blade.delete_buckets(names=[bucket.name])
            if res.status_code != 200:
                module.fail_json(
                    msg="Eradication for bucket {0} failed. "
                    "Error: {1}".format(module.params["name"], get_error_message(res))
                )
    module.exit_json(changed=changed)


def recover_bucket(module, blade):
    """Recover Bucket"""
    changed = True
    api_version = get_rest_api_version(blade)
    if not module.check_mode:
        if (
            LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
            and module.params["context"]
        ):
            res = blade.patch_buckets(
                names=[module.params["name"]],
                bucket=BucketPatch(destroyed=False),
                context_names=[module.params["context"]],
            )
        else:
            res = blade.patch_buckets(
                names=[module.params["name"]], bucket=BucketPatch(destroyed=False)
            )
        if res.status_code != 200:
            module.fail_json(
                msg="Object Store Bucket {0} Recovery failed. Error: {1}".format(
                    module.params["name"], get_error_message(res)
                )
            )
    module.exit_json(changed=changed)


def update_bucket(module, blade, bucket):
    """Update Bucket"""
    changed = False
    change_pac = False
    change_worm = False
    change_quota = False
    change_lock = False
    api_version = get_rest_api_version(blade)
    ctx = _context_kwargs(module, api_version)
    bucket_detail = bucket
    if LooseVersion(QUOTA_VERSION) <= LooseVersion(api_version):
        # decided before the first change, so that a refused task changes
        # nothing
        _check_hard_limit(module, bucket_detail)
        _check_kept_retention_pair(module, bucket_detail)
    if LooseVersion(VSO_VERSION) <= LooseVersion(api_version):
        if module.params["mode"] and bucket_detail.bucket_type != module.params["mode"]:
            module.warn("Changing bucket type is not permitted.")

    if module.params["versioning"] is not None and bucket.versioning != "none":
        # "absent" is the module's sentinel, not a valid API value, and versioning
        # can never return to "none" once enabled, so it always maps to "suspended"
        # whether the bucket is currently "enabled" or already "suspended".
        if module.params["versioning"] == "absent":
            versioning = "suspended"
        else:
            versioning = module.params["versioning"]
        if bucket.versioning != versioning:
            changed = True
            if not module.check_mode:
                if (
                    LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
                    and module.params["context"]
                ):
                    res = blade.patch_buckets(
                        names=[module.params["name"]],
                        bucket=BucketPatch(versioning=versioning),
                        context_names=[module.params["context"]],
                    )
                else:
                    res = blade.patch_buckets(
                        names=[module.params["name"]],
                        bucket=BucketPatch(versioning=versioning),
                    )
                if res.status_code != 200:
                    module.fail_json(
                        msg="Object Store Bucket {0} versioning change failed. Error: {1}".format(
                            module.params["name"], get_error_message(res)
                        )
                    )
    elif module.params["versioning"] not in [None, "absent"]:
        changed = True
        if not module.check_mode:
            if (
                LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
                and module.params["context"]
            ):
                res = blade.patch_buckets(
                    names=[module.params["name"]],
                    bucket=BucketPatch(versioning=module.params["versioning"]),
                    context_names=[module.params["context"]],
                )
            else:
                res = blade.patch_buckets(
                    names=[module.params["name"]],
                    bucket=BucketPatch(versioning=module.params["versioning"]),
                )
            if res.status_code != 200:
                module.fail_json(
                    msg="Object Store Bucket {0} versioning change failed. Error: {1}".format(
                        module.params["name"], get_error_message(res)
                    )
                )
    if LooseVersion(QUOTA_VERSION) <= LooseVersion(api_version):
        # Object lock configuration (after versioning, which object lock needs)
        lock_changes = _object_lock_changes(module, bucket_detail)
        if lock_changes:
            change_lock = True
            if not module.check_mode:
                res = blade.patch_buckets(
                    names=[module.params["name"]],
                    bucket=BucketPatch(
                        object_lock_config=ObjectLockConfigRequestBody(**lock_changes)
                    ),
                    **ctx
                )
                if res.status_code != 200:
                    module.fail_json(
                        msg="Failed to update object lock config for bucket {0}. "
                        "Error: {1}".format(
                            module.params["name"], get_error_message(res)
                        )
                    )
        if (
            module.params["retention_lock"] == "ratcheted"
            and bucket_detail.retention_lock != "ratcheted"
        ):
            # retention_lock can only ever be raised; unlocked (the option
            # default) is left alone so an unrelated update never warns.
            change_lock = True
            if not module.check_mode:
                res = blade.patch_buckets(
                    names=[module.params["name"]],
                    bucket=BucketPatch(retention_lock="ratcheted"),
                    **ctx
                )
                if res.status_code != 200:
                    module.fail_json(
                        msg="Failed to set retention_lock for bucket {0}. "
                        "Error: {1}".format(
                            module.params["name"], get_error_message(res)
                        )
                    )
        current_quota = {
            "quota": bucket_detail.quota_limit,
            "hard": bucket_detail.hard_limit_enabled,
        }
        new_quota = {
            "quota": bucket_detail.quota_limit,
            "hard": bucket_detail.hard_limit_enabled,
        }
        if module.params["quota"]:
            quota = human_to_bytes(module.params["quota"])
            if module.params["quota"] == "0":
                quota = None
                module.params["hard_limit"] = False
            if quota != current_quota["quota"]:
                change_quota = True
                new_quota["quota"] = human_to_bytes(module.params["quota"])
        if (
            module.params["hard_limit"] is not None
            and module.params["hard_limit"] != current_quota["hard"]
        ):
            change_quota = True
            new_quota["hard"] = module.params["hard_limit"]
        if current_quota != new_quota and not module.check_mode:
            if new_quota["quota"] is None or new_quota["quota"] == 0:
                bucket = BucketPatch(
                    quota_limit="",
                    hard_limit_enabled=False,
                )
            else:
                bucket = BucketPatch(
                    quota_limit=str(new_quota["quota"]),
                    hard_limit_enabled=new_quota["hard"],
                )
            if (
                LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
                and module.params["context"]
            ):
                res = blade.patch_buckets(
                    bucket=bucket,
                    names=[module.params["name"]],
                    context_names=[module.params["context"]],
                )
            else:
                res = blade.patch_buckets(bucket=bucket, names=[module.params["name"]])
            if res.status_code != 200:
                module.fail_json(
                    msg="Failed to update quota settings correctly for bucket {0}. "
                    "Error: {1}".format(module.params["name"], get_error_message(res))
                )
    if LooseVersion(MODE_VERSION) <= LooseVersion(api_version):
        current_pac = {
            "block_new_public_policies": bucket_detail.public_access_config.block_new_public_policies,
            "block_public_access": bucket_detail.public_access_config.block_public_access,
        }
        if module.params["block_new_public_policies"] is None:
            new_public_policies = current_pac["block_new_public_policies"]
        else:
            new_public_policies = module.params["block_new_public_policies"]
        if module.params["block_public_access"] is None:
            new_public_access = current_pac["block_public_access"]
        else:
            new_public_access = module.params["block_public_access"]
        new_pac = {
            "block_new_public_policies": new_public_policies,
            "block_public_access": new_public_access,
        }
        if current_pac != new_pac:
            change_pac = True
            pac = BucketPatch(
                public_access_config=PublicAccessConfig(
                    block_new_public_policies=new_pac["block_new_public_policies"],
                    block_public_access=new_pac["block_public_access"],
                )
            )
        if change_pac and not module.check_mode:
            if (
                LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
                and module.params["context"]
            ):
                res = blade.patch_buckets(
                    bucket=pac,
                    names=[module.params["name"]],
                    context_names=[module.params["context"]],
                )
            else:
                res = blade.patch_buckets(bucket=pac, names=[module.params["name"]])
            if res.status_code != 200:
                module.fail_json(
                    msg="Failed to update Public Access config correctly for bucket {0}. "
                    "Error: {1}".format(module.params["name"], get_error_message(res))
                )
    if LooseVersion(WORM_VERSION) <= LooseVersion(api_version):
        # eradication_mode is the only per-bucket eradication setting; the
        # delay and manual status are array-wide and rejected in main().
        current_mode = getattr(
            getattr(bucket_detail, "eradication_config", None),
            "eradication_mode",
            None,
        )
        new_mode = module.params["eradication_mode"]
        if new_mode and new_mode != current_mode:
            change_worm = True
            if not module.check_mode:
                res = blade.patch_buckets(
                    bucket=_eradication_mode_patch(new_mode),
                    names=[module.params["name"]],
                    **ctx
                )
                if res.status_code != 200:
                    module.fail_json(
                        msg="Failed to update Eradication config correctly for "
                        "bucket {0}. Error: {1}".format(
                            module.params["name"], get_error_message(res)
                        )
                    )
    module.exit_json(
        changed=(changed or change_pac or change_worm or change_quota or change_lock),
        **_not_public_result(module, bucket_detail, api_version)
    )


def eradicate_bucket(module, blade, bucket):
    """Eradicate Bucket, under the name the array returned for it"""
    changed = True
    api_version = get_rest_api_version(blade)
    if not module.check_mode:
        if (
            LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
            and module.params["context"]
        ):
            res = blade.delete_buckets(
                names=[bucket.name], context_names=[module.params["context"]]
            )
        else:
            res = blade.delete_buckets(names=[bucket.name])
        if res.status_code != 200:
            module.fail_json(
                msg="Object Store Bucket {0} eradication failed. Error: {1}".format(
                    module.params["name"], get_error_message(res)
                )
            )
    module.exit_json(changed=changed)


def main():
    argument_spec = purefb_argument_spec()
    argument_spec.update(
        dict(
            name=dict(required=True),
            account=dict(required=True),
            eradicate=dict(default="false", type="bool"),
            mode=dict(
                type="str",
                choices=["classic", "multi-site-writable"],
            ),
            retention_mode=dict(
                type="str", choices=["compliance", "governance", "safemode", ""]
            ),
            default_retention=dict(type="str"),
            retention_lock=dict(
                type="str", choices=["ratcheted", "unlocked"], default="unlocked"
            ),
            hard_limit=dict(type="bool"),
            block_new_public_policies=dict(type="bool"),
            block_public_access=dict(type="bool"),
            object_lock_enabled=dict(type="bool", default=False),
            freeze_locked_objects=dict(type="bool", default=False),
            quota=dict(type="str"),
            versioning=dict(type="str", choices=["enabled", "suspended", "absent"]),
            state=dict(default="present", choices=["present", "absent"]),
            eradication_delay=dict(type="int"),
            eradication_mode=dict(
                type="str", choices=["permission-based", "retention-based"]
            ),
            manual_eradication=dict(type="bool"),
            context=dict(type="str", default=""),
        )
    )

    module = AnsibleModule(argument_spec, supports_check_mode=True)

    if not HAS_PYPURECLIENT:
        module.fail_json(msg="py-pure-client sdk is required")

    # No bucket and no account has a name that is empty or holds a comma, *
    # or a control character, as a whole or in the realm it names: with
    # state absent such a bucket is absent, which is settled before the
    # array is contacted. Any other state is left alone.
    absent_unless_one_object_name(module, ["name", "account"])
    absent_unless_one_object_name(module, _name_parts(module))

    if module.params["state"] == "present" and (
        module.params["eradication_delay"] is not None
        or module.params["manual_eradication"] is not None
    ):
        # Both fields are read-only on a bucket at every REST API version
        # (py-pure-client strips them from BucketEradicationConfig requests
        # and the array answers "Invalid body parameter" when they are sent).
        # A bucket inherits them from the array-wide eradication config.
        # Removing a bucket does not use them, so they are not checked then.
        module.fail_json(
            msg="eradication_delay and manual_eradication are read-only on a "
            "bucket: Purity//FB inherits them from the array-wide eradication "
            "config (REST PATCH /arrays eradication_config, CLI purearray "
            "eradication-config setattr). Only eradication_mode can be set "
            "per bucket."
        )

    # Decided from the names and, for state present, the quota text alone,
    # before the array is asked or changed
    _check_one_name(module)
    _check_same_realm(module)
    _check_quota(module)

    state = module.params["state"]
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

    # From REST 2.12 classic is no longer the default mode
    if LooseVersion(MODE_VERSION) <= LooseVersion(api_version):
        if not module.params["mode"]:
            module.params["mode"] = "multi-site-writable"
    elif not module.params["mode"]:
        module.params["mode"] = "classic"
    account = get_s3acc(module, blade)
    if not account and state == "present":
        module.fail_json(
            msg="Object Store Account {0} does not exist.".format(
                module.params["account"]
            )
        )
    if not account:
        # state is absent. The array says "does not exist" for an account of
        # a realm the identity of the task is not shown as well, so that is
        # ruled out before the account is taken as absent.
        _check_realm_is_shown(module, blade, api_version)
    bucket = get_bucket(module, blade)
    if bucket:
        _check_account(module, bucket, account)
    if not account:
        # An account that does not exist has no bucket, so there is nothing
        # to remove. A bucket of that name in another account has just been
        # refused; one that the array still returns for the missing account
        # is not touched either. The message passes on what the array said:
        # it gives the same answer for an account outside of any realm that
        # a realm-scoped identity is not shown.
        if bucket:
            module.fail_json(
                msg="Bucket {0} exists, but the array reports that Object "
                "Store Account {1} does not exist.".format(
                    module.params["name"], module.params["account"]
                )
            )
        module.exit_json(
            changed=False,
            msg="The array reports that Object Store Account {0} does not "
            "exist, so bucket {1} is taken as absent.".format(
                module.params["account"], module.params["name"]
            ),
        )
    if module.params["eradicate"] and state == "present":
        module.warn("Eradicate flag ignored without state=absent")

    if state == "present" and not bucket:
        _check_public_bucket(module, account, api_version)
        _check_new_hard_limit(module, account, api_version)
        create_bucket(module, blade)
    elif state == "present" and bucket and bucket.destroyed:
        recover_bucket(module, blade)
    elif state == "absent" and bucket and not bucket.destroyed:
        delete_bucket(module, blade, bucket)
    elif state == "present" and bucket:
        update_bucket(module, blade, bucket)
    elif (
        state == "absent" and bucket and bucket.destroyed and module.params["eradicate"]
    ):
        eradicate_bucket(module, blade, bucket)
    elif state == "absent" and not bucket:
        module.exit_json(changed=False)

    module.exit_json(changed=False)


if __name__ == "__main__":
    main()
