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
module: purefb_policy
version_added: '1.0.0'
short_description: Manage FlashBlade policies
description:
- Manage policies for filesystem, file replica links and object store access.
- To update an existing snapshot policy rule, you must first delete the
  original rule and then add the new rule to replace it. Purity's best-fit
  will try to ensure that any required snapshots deleted on the deletion of
  the first rule will be recovered as long replacement rule is added before
  the snapshot eradication period is exceeded (usuually 24 hours).
- Network access policies cannot be created or deleted on FlashBlade.
  I(policy_type=network) manages the rules of an existing network access
  policy (normally C(default-network-access-policy)).
- Rule fields that are not set in a task keep their current value when an
  existing rule is updated; the documented defaults are only applied when a
  new rule is created.
- Snapshot, NFS, SMB client, SMB share and WORM policies can be managed in a
  realm by naming them C(realm::name). An object store access policy is in
  the realm of its I(account). Network access policies are not realm objects.
- An administrator whose access is limited to a realm must use the
  realm-qualified name; a name without a realm is not placed in, or resolved
  to, the realm of the administrator.
author:
- Everpure Ansible Team (@sdodsley) <pure-ansible-team@everpuredata.com>
options:
  state:
    description:
    - Create or delete policy.
    - I(copy) copies a single rule for Object Store Access Policies
      (I(rule) and I(target) in C(account/policy) form are required).
    - For snapshot, NFS, SMB and WORM policies I(copy) creates I(target) as a
      new policy with the same settings and rules as I(name).
    - Network access policies cannot be copied.
    - With I(absent) a policy, rule, user or member that does not exist is
      reported as unchanged. A value that cannot be the name of one policy,
      account, rule or user, because it is empty or holds a comma or C(*),
      is reported as unchanged with a warning, and nothing is removed. With
      I(state=absent) one name with a comma before or after it, such as
      C(name,), is that name, as the array reads it, also as an entry of a
      list.
    - With I(absent) the whole policy is removed only when none of the
      options that select a part of it is given. These are I(rule) and
      I(user) for an access policy, I(client) for an NFS, SMB client or
      network access policy, I(principal) for an SMB share policy, and
      I(at), I(timezone), I(every), I(keep_for), I(filesystem) and
      I(replica_link) for a snapshot policy. Such an option given as an
      empty string, an empty list or 0 selects nothing, so the task is
      reported as unchanged with a warning and the policy is kept.
    default: present
    type: str
    choices: [ absent, present, copy ]
  target:
    description:
    - Name of policy to copy rule to, or name of the new policy to create
      when copying a whole policy.
    - The target can be in another realm than I(name), or outside of any
      realm, for an administrator with access to both. Give it as
      C(realm::name), or as C(realm::account/policy) for an access policy.
    type: str
    version_added: "1.9.0"
  target_rule:
    description:
    - Name of the rule to copy the existing rule to.
    - If not defined the existing rule name is used.
    type: str
    version_added: "1.9.0"
  policy_type:
    description:
    - Type of policy
    default: snapshot
    type: str
    choices: [ snapshot, access, nfs, smb_share, smb_client, network, worm ]
    version_added: "1.9.0"
  account:
    description:
    - Name of Object Store account policy applies to.
    - B(Special Case) I(pure policy) is used for the system-wide S3 policies
    - For an account in a realm use C(realm::account). The policy is then in
      that realm; the realm never goes on I(name).
    type: str
    version_added: "1.9.0"
  rule:
    description:
    - Name of the rule for the Object Store Access Policy
    - Rules in system wide policies cannot be deleted or modified
    type: str
    version_added: "1.9.0"
  effect:
    description:
    - Allow S3 requests that match all of the I(actions) item selected.
      Rules are additive.
    - Also the effect of a network access policy rule.
    - Defaults to I(allow) when a new rule is created.
    type: str
    choices: [ allow, deny ]
    version_added: "1.9.0"
  actions:
    description:
    - List of permissions to grant, for example C(s3:GetObject) or
      C(s3:PutObjectTagging). C(s3:*) grants every action.
    - Actions are validated against the list the array publishes
      (GET /object-store-access-policy-actions, REST 2.2 and later), so an
      action introduced by a later Purity//FB release is accepted without a
      collection update. The task fails naming any action the array does
      not know. The collection's built-in list is used only when the array
      cannot be asked.
    - System-wide policy rules cannot be deleted or modified
    type: list
    elements: str
    version_added: "1.9.0"
  object_resources:
    description:
    - List of bucket names and object paths, with a wildcard (*) to
      specify objects in a bucket; e.g., bucket1, bucket1/*, bucket2,
      bucket2/*.
    - System-wide policy rules cannot be deleted or modified
    type: list
    elements: str
    version_added: "1.9.0"
  source_ips:
    description:
    - List of IPs and subnets from which this rule should allow requests;
      e.g., 10.20.30.40, 10.20.30.0/24, 2001:DB8:1234:5678::/64.
    - System-wide policy rules cannot be deleted or modified
    type: list
    elements: str
    version_added: "1.9.0"
  s3_prefixes:
    description:
    - List of 'folders' (object key prefixes) for which object listings
      may be requested.
    - System-wide policy rules cannot be deleted or modified
    type: list
    elements: str
    version_added: "1.9.0"
  s3_delimiters:
    description:
    - List of delimiter characters allowed in object list requests.
    - Grants permissions to list 'folder names' (prefixes ending in a
      delimiter) instead of object keys.
    - System-wide policy rules cannot be deleted or modified
    type: list
    elements: str
    version_added: "1.9.0"
  ignore_enforcement:
    description:
    - Certain combinations of actions and other rule elements are inherently
      ignored if specified together in a rule.
    - If set to true, operations which attempt to set these combinations will fail.
    - If set to false, such operations will instead be allowed.
    type: bool
    default: true
    version_added: "1.9.0"
  user:
    description:
    - User in the I(account) that the policy is granted to.
    type: str
    version_added: "1.9.0"
  force_delete:
    description:
    - Force the deletion of a Object Store Access Policy is this
      has attached users.
    - WARNING This can have undesired side-effects.
    - System-wide policies cannot be deleted
    type: bool
    default: false
    version_added: "1.9.0"
  name:
    description:
    - Name of the policy
    - To manage a snapshot, NFS, SMB or WORM policy in a realm use
      C(realm::name).
    - The name of an object store access policy never carries a realm, see
      I(account).
    - Required for every policy type.
    - With I(state=present) and I(state=copy) the task is about one policy.
      A I(name) or I(account) with a C(*), which the array reads as a
      pattern, fails the task.
    type: str
  enabled:
    description:
    - State of policy
    type: bool
    default: true
  every:
    description:
    - Interval between snapshots in seconds
    - Range available 300 - 31536000 (equates to 5m to 365d)
    type: int
  keep_for:
    description:
    - How long to keep snapshots for
    - Range available 300 - 31536000 (equates to 5m to 365d)
    - Must not be set less than I(every)
    type: int
  at:
    description:
    - Provide a time in 12-hour AM/PM format, eg. 11AM
    type: str
  timezone:
    description:
    - Time Zone used for the I(at) parameter
    - If not provided, the module will attempt to get the current local timezone from the server
    type: str
  filesystem:
    description:
    - List of filesystems to add to a policy on creation
    - To amend policy members use the I(everpure.flashblade.purefb_fs) module
    - The file systems of a policy in a realm are named C(realm::filesystem)
      and must be in the realm of the policy. A policy that is not in a realm
      only takes file systems outside of any realm. An attempt to add any
      other file system is refused before the policy is created or changed.
    type: list
    elements: str
  replica_link:
    description:
    - List of filesystem replica links to add to a policy on creation
    - To amend policy members use the I(everpure.flashblade.purefb_fs_replica) module
    - A replica link is named after its local file system, which must be in
      the same realm as the policy, or outside of any realm when the policy
      is (C(realm::filesystem) for a policy in a realm).
    type: list
    elements: str
  access:
    description:
    - Specifies access control for the export policy rule
    - Defaults to I(root-squash) when a new rule is created.
    type: str
    choices: [ root-squash, all-squash, no-squash ]
    version_added: "1.9.0"
  anonuid:
    description:
    - Any user whose UID is affected by an I(access) of `root_squash` or `all_squash`
      will have their UID mapped to anonuid.
      The default is null, which means 65534.
    type: int
    version_added: "1.9.0"
  anongid:
    description:
    - Any user whose GID is affected by an I(access) of `root_squash` or `all_squash`
      will have their GID mapped to anongid.
      The default anongid is null, which means 65534.
    type: int
    version_added: "1.9.0"
  atime:
    description:
    - After a read operation has occurred, the inode access time is updated only if any
      of the following conditions is true; the previous access time is less than the
      inode modify time, the previous access time is less than the inode change time,
      or the previous access time is more than 24 hours ago.
    - If set to false, disables the update of inode access times after read operations.
    - Defaults to true when a new rule is created.
    type: bool
    version_added: "1.9.0"
  client:
    description:
    - Specifies the clients that will be permitted to access the export.
    - Accepted notation is a single IP address, subnet in CIDR notation, netgroup, or
      anonymous (*).
    - Required to create an SMB client policy, which is created with its
      first rule.
    - With I(state=present) the rule of exactly this client, letter case
      aside, is created or updated. A C(*) in I(client) never selects the
      rule of another client. A netgroup (C(@name)) is taken as written,
      the array keeps netgroups that differ in letter case apart.
    - With I(state=absent) every rule of the policy whose client is exactly
      I(client) is removed, and no other rule.
    type: str
    version_added: "1.9.0"
  fileid_32bit:
    description:
    - Whether the file id is 32 bits or not.
    - Defaults to false when a new rule is created.
    type: bool
    version_added: "1.9.0"
  permission:
    description:
    - Specifies which read-write client access permissions are allowed for the export.
    - Defaults to I(ro) when a new rule is created.
    type: str
    choices: [ rw, ro ]
    version_added: "1.9.0"
  secure:
    description:
    - If true, this prevents NFS access to client connections coming from non-reserved ports.
    - If false, allows NFS access to client connections coming from non-reserved ports.
    - Applies to NFSv3, NFSv4.1, and auxiliary protocols MOUNT and NLM.
    - Defaults to false when a new rule is created.
    type: bool
    version_added: "1.9.0"
  security:
    description:
    - The security flavors to use for accessing files on this mount point.
    - If the server does not support the requested flavor, the mount operation fails.
    - I(sys) trusts the client to specify users identity.
    - I(krb) provides cryptographic proof of a users identity in each RPC request.
    - I(krb5i) adds integrity checking to krb5, to ensure the data has not been tampered with.
    - I(krb5p) adds integrity checking and encryption to krb5.
    - Defaults to C([sys]) when a new rule is created.
    type: list
    elements: str
    choices: [ sys, krb5, krb5i, krb5p ]
    version_added: "1.9.0"
  before_rule:
    description:
    - The index of the client rule to insert or move a client rule before.
    - A rule that is at this index, or directly before it, is in place.
    - A new NFS or SMB client policy is created with its first rule, which
      has no other rule to be before. As long as that rule is the only rule
      of the policy, or the task names no I(client), an index that does not
      exist is not looked at, so the task can be repeated.
    - Not supported for SMB share policies, whose rules are unordered.
    type: int
    version_added: "1.9.0"
  rename:
    description:
    - New name for policy
    - Applies to NFS, SMB and network access policies.
    - WORM data policies cannot be renamed.
    - Snapshot policies cannot be renamed on any Purity//FB release (4.6.4 ignores
      the new name, 4.8.8 rejects the request); the module fails rather than
      report a rename the array did not perform.
    - A policy cannot be moved into, out of or between realms. For a policy
      in a realm give the new name without a realm, in which case the policy
      keeps its realm, or as C(realm::name) with the realm of I(name). Any
      other realm is refused.
    - If I(name) no longer exists and a policy with the new name does, the
      rename is taken as already applied. For NFS, SMB, network access,
      snapshot and WORM policies the task fails when neither policy exists,
      or when I(name) exists and another policy already has the new name.
    type: str
    version_added: "1.10.0"
  destroy_snapshots:
    description:
    - This parameter must be set to true in order to modify a policy such that local or remote snapshots would be destroyed.
    type: bool
    version_added: '1.11.0'
    default: false
  principal:
    description:
     - The user or group who is the subject of this rule, and their domain
     - Required to create an SMB share policy, which is created with its
       first rule. That rule must allow or deny at least I(read).
     - With I(state=present) the rule of exactly this principal is created
       or updated. A rule for the principal in another letter case is
       updated when it is the only one.
     - With I(state=absent) the rule of exactly this principal is removed.
       A rule for the principal in another letter case is removed when it
       is the only one.
     - A policy can hold rules whose principals differ only in letter case.
       When it holds several and none is written as I(principal), the task
       fails for either state, because it does not say which rule it is
       about.
     - A principal is the name of one user or group. The array accepts no
       C(*) in it, so with I(state=present) such a principal fails the task.
    type: str
    version_added: '1.12.0'
  change:
    description:
     - The state of the SMB share principals Change access permission.
     - Setting to "" will clear the current setting
     - Share permissions form the ladder I(read), I(change), I(full_control)
       with a single effect per rule. Setting a level applies its effect to
       the levels below it; a level set to the opposite effect above the
       granted ones, or to "", is not granted, as the array stores it.
    type: str
    choices: [ allow, deny, "" ]
    version_added: '1.12.0'
  read:
    description:
     - The state of the SMB share principals Read access permission.
     - Setting to "" will clear the current setting
     - See I(change) for how the share permission levels interact.
    type: str
    choices: [ allow, deny, "" ]
    version_added: '1.12.0'
  full_control:
    description:
     - The state of the SMB share principals Full Control access permission.
     - Setting to "" will clear the current setting
     - See I(change) for how the share permission levels interact.
    type: str
    choices: [ allow, deny, "" ]
    version_added: '1.12.0'
  smb_encryption:
    description:
     - The status of SMB encryption in a client policy rule
     - Defaults to I(optional) when a new rule is created.
    type: str
    choices: [ disabled, optional, required ]
    version_added: '1.12.0'
  desc:
    description:
    - A description of an object store policy,
      optionally specified when the policy is created.
    - Cannot be modified for an existing policy.
    type: str
    default: ""
    version_added: '1.14.0'
  interfaces:
    description:
    - Specifies which product interfaces the network access policy rule
      applies to, whether it is permitting or denying access.
    - Required for I(policy_type=network) unless I(state=absent); only used
      when a rule is created or updated.
    - A policy can hold several rules for one I(client), each for other
      interfaces. The rule with exactly these interfaces is then the one
      that is updated, and a rule is added when the client has none with
      them. The only rule of a client is updated to these interfaces.
    type: list
    elements: str
    choices: [ "management-ssh", "management-rest-api", "management-web-ui", "snmp", "local-network-superuser-password-access" ]
    version_added: '1.17.0'
  max_retention:
    description:
      - The maximum retention period of the WORM file system.
      - Between 1 second and 100 years.
      - Cannot be less than the I(min_retention).
      - Valid values are weeks (w), days(d), hours(h), minutes(m) and seconds(s).
    type: str
    version_added: '1.19.0'
  min_retention:
    description:
      - The minimum retention period of the WORM file system.
      - Between 1 second and 100 years.
      - Cannot be greater than the I(max_retention).
      - Valid values are weeks (w), days(d), hours(h), minutes(m) and seconds(s).
    type: str
    version_added: '1.19.0'
  default_retention:
    description:
      - The retention period used for committing files to WORM status.
        Will be applied if no access time is provided, or the access time is less than the current server time.
        Between I(min_retention) and I(max_retention) periods.
      - Also the retention period applied to files committed by autocommit.
      - Valid values are weeks (w), days(d), hours(h), minutes(m) and seconds(s).
    type: str
    version_added: '1.19.0'
  retention_lock:
    description:
      - State of policy attributes after creation.
      - If set to I(locked) then values of the policy attributes are not allowed to change.
      - If set to I(unlocked) then values of the policy attributes can be changed.
      - A new policy is created I(unlocked) when not set.
      - Changing from I(unlocked) to I(locked) is allowed, but to change from I(locked) to I(unlocked)
        will require support from Everpure Technical Services.
    type: str
    choices: [ locked, unlocked ]
    version_added: '1.19.0'
  commit_mode:
    description:
      - How files on a WORM file system are committed to WORM status.
      - Only applies when I(policy_type) is C(worm).
      - I(manual) allows only an explicit commit by the client, I(autocommit)
        commits a file automatically once it has been inactive for
        I(autocommit_delay_period), and I(hybrid) allows both.
      - A new policy defaults to I(manual) when not set.
      - Requires Purity//FB 4.8.6 (REST 2.29) or later.
    type: str
    choices: [ manual, autocommit, hybrid ]
    version_added: '1.30.0'
  autocommit_delay_on:
    description:
      - The file timestamp the autocommit inactivity period is measured from,
        either the creation time or the last modification time.
      - Only applies when I(policy_type) is C(worm).
      - A new policy defaults to I(last_modification) when not set.
      - Requires Purity//FB 4.8.6 (REST 2.29) or later.
    type: str
    choices: [ creation, last_modification ]
    version_added: '1.30.0'
  autocommit_delay_period:
    description:
      - The period of inactivity after which autocommit commits a file,
        using I(default_retention) as its retention period.
      - Only applies when I(policy_type) is C(worm).
      - Valid values are weeks (w), days(d), hours(h), minutes(m) and seconds(s).
      - A new policy defaults to 24 hours (C(24h)) when not set.
      - Requires Purity//FB 4.8.6 (REST 2.29) or later.
    type: str
    version_added: '1.30.0'
  context:
    description:
    - Name of fleet member on which to perform the operation.
    - This requires the array receiving the request is a member of a fleet
      and the context name to be a member of the same fleet.
    - An array on a Purity//FB version without fleets (REST API below 2.17)
      takes no context. There the option is ignored and the task is carried
      out on the array that receives the request.
    - Network access policies take no context. On an array with fleets a
      task for one is refused when I(context) names another array than the
      one that receives the request.
    type: str
    default: ""
    version_added: "1.22.0"
extends_documentation_fragment:
- everpure.flashblade.everpure.fb
"""

EXAMPLES = r"""
- name: Create a simple snapshot policy with no rules
  everpure.flashblade.purefb_policy:
    name: test_policy
    policy_type: snapshot
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6
- name: Create a snapshot policy and connect to existing filesystems and filesystem replica links
  everpure.flashblade.purefb_policy:
    name: test_policy_with_members
    policy_type: snapshot
    filesystem:
      - fs1
      - fs2
    replica_link:
      - rl1
      - rl2
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6
- name: Create a snapshot policy with rules
  everpure.flashblade.purefb_policy:
    name: test_policy2
    policy_type: snapshot
    at: 11AM
    keep_for: 86400
    every: 86400
    timezone: Asia/Shanghai
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6
- name: Delete filesystem foo from snapshot policy
  everpure.flashblade.purefb_policy:
    name: test_policy
    policy_type: snapshot
    filesystem: foo
    state: absent
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6
- name: Delete a snapshot policy
  everpure.flashblade.purefb_policy:
    name: test_policy
    policy_type: snapshot
    state: absent
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6
- name: Create an empty object store access policy
  everpure.flashblade.purefb_policy:
    name: test_os_policy
    account: test
    policy_type: access
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6
- name: Create an empty object store access policy and assign user
  everpure.flashblade.purefb_policy:
    name: test_os_policy
    account: test
    policy_type: access
    user: fred
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6
- name: Create a object store access policy with simple rule
  everpure.flashblade.purefb_policy:
    name: test_os_policy_rule
    policy_type: access
    account: test
    rule: rule1
    actions: "s3:*"
    object_resources: "*"
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6
- name: Create an object store access policy rule for object tagging
  everpure.flashblade.purefb_policy:
    name: test_os_policy_tagging
    policy_type: access
    account: test
    rule: tagging
    actions:
      - s3:GetObjectTagging
      - s3:PutObjectTagging
      - s3:DeleteObjectTagging
    object_resources: "*"
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6
- name: Create an SMB client policy with a client rule
  everpure.flashblade.purefb_policy:
    name: test_smb_client
    policy_type: smb_client
    client: "10.0.1.0/24"
    permission: rw
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6
- name: Create an empty NFS export policy
  everpure.flashblade.purefb_policy:
    name: test_nfs_export
    policy_type: nfs
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6
- name: Create an NFS export policy with a client rule
  everpure.flashblade.purefb_policy:
    name: test_nfs_export
    policy_type: nfs
    atime: true
    client: "10.0.1.0/24"
    secure: true
    security: [sys, krb5]
    permission: rw
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6
- name: Create a new rule for an existing NFS export policy
  everpure.flashblade.purefb_policy:
    name: test_nfs_export
    policy_type: nfs
    atime: true
    client: "10.0.2.0/24"
    security: sys
    permission: ro
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6
- name: Delete a client rule from an NFS export policy
  everpure.flashblade.purefb_policy:
    name: test_nfs_export
    client: "10.0.1.0/24"
    policy_type: nfs
    state: absent
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6
- name: Delete an NFS export policy and all associated rules
  everpure.flashblade.purefb_policy:
    name: test_nfs_export
    state: absent
    policy_type: nfs
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6
- name: Delete a rule from an object store access policy
  everpure.flashblade.purefb_policy:
    name: test_os_policy_rule
    account: test
    policy_type: access
    rule: rule1
    state: absent
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6
- name: Delete a user from an object store access policy
  everpure.flashblade.purefb_policy:
    name: test_os_policy_rule
    account: test
    user: fred
    policy_type: access
    state: absent
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6
- name: Delete an object store access policy with attached users (USE WITH CAUTION)
  everpure.flashblade.purefb_policy:
    name: test_os_policy_rule
    account: test
    policy_type: access
    force_delete: true
    state: absent
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6
- name: Delete an object store access policy with no attached users
  everpure.flashblade.purefb_policy:
    name: test_os_policy_rule
    account: test
    policy_type: access
    state: absent
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6
- name: Copy an object store access policy rule to another existing policy
  everpure.flashblade.purefb_policy:
    name: test_os_policy_rule
    policy_type: access
    account: test
    target: "account2/anotherpolicy"
    target_rule: new_rule1
    state: copy
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6
- name: Rename an NFS Export Policy
  everpure.flashblade.purefb_policy:
    name: old_name
    policy_type: nfs
    rename: new_name
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6
- name: Copy an NFS Export Policy, including its rules, to a new policy
  everpure.flashblade.purefb_policy:
    name: test_nfs_export
    policy_type: nfs
    target: test_nfs_export_copy
    state: copy
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6
- name: Add a rule to the default network access policy
  everpure.flashblade.purefb_policy:
    name: default-network-access-policy
    policy_type: network
    client: 10.0.1.0/24
    effect: deny
    interfaces:
      - management-ssh
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6
- name: Create a WORM Data Policy
  everpure.flashblade.purefb_policy:
    name: worm1
    policy_type: worm
    default_retention: 5d
    min_retention: 20h
    max_retention: 52w
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6
- name: Create a WORM Data Policy that commits files automatically
  everpure.flashblade.purefb_policy:
    name: worm_auto
    policy_type: worm
    default_retention: 5d
    min_retention: 20h
    max_retention: 52w
    commit_mode: autocommit
    autocommit_delay_on: creation
    autocommit_delay_period: 2h
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6
- name: Create an NFS export policy with a client rule in realm realm1
  everpure.flashblade.purefb_policy:
    name: realm1::exports
    policy_type: nfs
    client: "10.0.1.0/24"
    permission: rw
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6
- name: Rename the NFS export policy, which stays in realm realm1
  everpure.flashblade.purefb_policy:
    name: realm1::exports
    policy_type: nfs
    rename: exports_old
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6
- name: Create a snapshot policy in realm realm1 for a file system of that realm
  everpure.flashblade.purefb_policy:
    name: realm1::daily
    policy_type: snapshot
    every: 86400
    keep_for: 604800
    filesystem:
      - realm1::fs1
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6
- name: Create an object store access policy for an account in realm realm1
  everpure.flashblade.purefb_policy:
    name: read_only
    account: realm1::acct
    policy_type: access
    rule: rule1
    actions: "s3:GetObject"
    object_resources: "*"
    fb_url: 10.10.10.2
    api_token: T-9f276a18-50ab-446e-8a0c-666a3529a1b6
"""

RETURN = r"""
"""

HAS_PYPURECLIENT = True
try:
    from pypureclient.flashblade import (
        PolicyRuleObjectAccessCondition,
        PolicyRuleObjectAccessPost,
        NfsExportPolicy,
        NfsExportPolicyRule,
        Policy,
        SnapshotPolicyPatch,
        PolicyRule,
        SmbSharePolicyRule,
        SmbSharePolicy,
        SmbClientPolicyRule,
        SmbClientPolicy,
        ObjectStoreAccessPolicyPost,
        NetworkAccessPolicy,
        NetworkAccessPolicyRule,
        WormAutocommitConfig,
        WormDataPolicy,
    )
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
from ansible_collections.everpure.flashblade.plugins.module_utils.version import (
    LooseVersion,
)
from ansible_collections.everpure.flashblade.plugins.module_utils.common import (
    _findstr,
    absent_unless_one_object_name,
    context_not_in_fleet,
    get_error_message,
    get_rest_api_version,
    one_object_name,
    removed_object_name,
    same_object_name,
)
from ansible_collections.everpure.flashblade.plugins.module_utils.time_utils import (
    TimeConversionError,
    time_to_milliseconds,
)

NFS_POLICY_API_VERSION = "2.3"
NFS_RENAME_API_VERSION = "2.4"
SMB_POLICY_API_VERSION = "2.10"
SMB_ENCRYPT_API_VERSION = "2.11"
NET_POLICY_API_VERSION = "2.13"
WORM_POLICY_API_VERSION = "2.15"
CONTEXT_API_VERSION = "2.17"
# From REST 2.22 GET /arrays takes a fleet context.
ARRAY_CONTEXT_API_VERSION = "2.22"
# From REST 2.22 the NFS export rule anonuid/anongid are integers on the wire;
# older arrays declare and accept them only as strings.
NFS_ANON_INT_API_VERSION = "2.22"
# From REST 2.29 (Purity//FB 4.8.6) a WORM data policy carries commit_mode and
# the autocommit configuration.
WORM_AUTOCOMMIT_API_VERSION = "2.29"
# GET /object-store-access-policy-actions lists the rule actions the array
# accepts. It grows with Purity//FB releases, so `actions` is validated
# against it rather than against a list frozen in the collection.
OS_ACTIONS_API_VERSION = "2.2"
# Used only when the array cannot be asked for its own catalogue.
_OS_ACCESS_ACTIONS_FALLBACK = (
    "s3:*",
    "s3:AbortMultipartUpload",
    "s3:BypassGovernanceRetention",
    "s3:CreateBucket",
    "s3:DeleteBucket",
    "s3:DeleteObject",
    "s3:DeleteObjectTagging",
    "s3:DeleteObjectVersion",
    "s3:DeleteObjectVersionTagging",
    "s3:ExtendSafemodeRetentionPeriod",
    "s3:GetBucketAcl",
    "s3:GetBucketCORS",
    "s3:GetBucketLocation",
    "s3:GetBucketPolicy",
    "s3:GetBucketPolicyStatus",
    "s3:GetBucketPublicAccessBlock",
    "s3:GetBucketVersioning",
    "s3:GetLifecycleConfiguration",
    "s3:GetObject",
    "s3:GetObjectAcl",
    "s3:GetObjectLegalHold",
    "s3:GetObjectLockConfiguration",
    "s3:GetObjectRetention",
    "s3:GetObjectTagging",
    "s3:GetObjectVersion",
    "s3:GetObjectVersionTagging",
    "s3:ListAllMyBuckets",
    "s3:ListBucket",
    "s3:ListBucketMultipartUploads",
    "s3:ListBucketVersions",
    "s3:ListMultipartUploadParts",
    "s3:PutBucketVersioning",
    "s3:PutLifecycleConfiguration",
    "s3:PutObject",
    "s3:PutObjectLegalHold",
    "s3:PutObjectLockConfiguration",
    "s3:PutObjectRetention",
    "s3:PutObjectTagging",
    "s3:PutObjectVersionTagging",
    "s3:ResolveSafemodeConflicts",
)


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
            rcode, stdout, stderr = module.run_command(timedatectl)
            if rcode == 0 and stdout:
                line = _findstr(stdout, "Time zone")
                full_tz = line.split(":", 1)[1].rstrip()
                timezone = full_tz.split()[0]
                return timezone
            else:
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
            rcode, stdout, stderr = module.execute(systemsetup, "-gettimezone")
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


def _context_kwargs(module, versions):
    """Return the ``context_names`` keyword for fleet-aware SDK calls.

    An empty dict is returned when the array is below the context API version
    or no context is set, so callers can always splat the result.
    """
    if (
        LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
        and module.params["context"]
    ):
        return {"context_names": [module.params["context"]]}
    return {}


def _realm_of(name):
    """Return the realm of a realm::name name, empty for an array-level name."""
    return (name or "").rpartition("::")[0]


def _leaf(name):
    """Return a name without its realm."""
    return (name or "").rpartition("::")[2]


def _lookup(module, res, what, name):
    """Return the first item of a read by name, or None when it does not exist.

    Only the array's "does not exist" answer means absent. Any other
    failure, such as a read the array refuses to the administrator, fails
    the task with the array's message instead of passing for a missing
    object, which would let state=absent report ok or state=present attempt
    a create.
    """
    if res.status_code == 200:
        items = list(res.items)
        return items[0] if items else None
    error = get_error_message(res)
    if "does not exist" in str(error).lower():
        return None
    _read_refused(module, res, "{0} {1}".format(what, name), error)


def _read_refused(module, res, what, error):
    """Fail the task for a read the array refused.

    A context that names an array that is not in the fleet is said as such,
    for every state; any other refusal is reported with the array's message.
    """
    module.fail_json(
        msg=context_not_in_fleet(res, module.params["context"])
        or "Failed to read {0}. Error: {1}".format(what, error)
    )


def _local_array_name(module, blade):
    """Return the name of the array that receives the requests, failing
    with the array's message when it cannot be read."""
    res = blade.get_arrays()
    if res.status_code != 200:
        module.fail_json(
            msg="Failed to read the name of the array. Error: {0}".format(
                get_error_message(res)
            )
        )
    arrays = list(res.items)
    if not arrays:
        module.fail_json(
            msg="Failed to read the name of the array. Error: the array "
            "returned no array."
        )
    return arrays[0].name


def _refuse_context_of_another_array(module, blade, context, versions):
    """Fail a network access policy task whose context names another array.

    The network-access-policies endpoints take no fleet context, so every
    request of such a task goes to the array that receives it. A task that
    names another array in I(context) would read, change and remove rules
    of the wrong array, so it is refused before any policy is read.

    The array is asked about the context first, with a read that does take
    one: a context that names no array of the fleet fails with the same
    message as for every other policy type. That read takes a context from
    REST 2.22; below it the context is only compared with the name of the
    array that receives the requests.
    """
    if LooseVersion(ARRAY_CONTEXT_API_VERSION) <= LooseVersion(versions):
        res = blade.get_arrays(context_names=[context])
        if res.status_code != 200:
            _read_refused(
                module,
                res,
                "array {0}, named in context".format(context),
                get_error_message(res),
            )
    local = _local_array_name(module, blade)
    if not same_object_name(local, context):
        module.fail_json(
            msg="Network access policies take no context. The requests of "
            "this task go to array {0}, not to {1}, the array named in "
            "context.".format(local, context)
        )


def _stored_name(item, given):
    """Return the name of I(item) as the array stores it, to remove it under.

    The array finds a name in another letter case and with blanks around it,
    but a removing request can refuse that spelling. I(given), the name the
    task gave, is the fallback for an item without a name.
    """
    name = getattr(item, "name", None)
    return name if isinstance(name, str) and name else given


# The options that select, for each policy type, what a removing task removes
# from the policy. A task that gives none of them removes the whole policy.
_REMOVAL_SELECTORS = {
    "access": ("rule", "user"),
    "nfs": ("client",),
    "smb_client": ("client",),
    "network": ("client",),
    "smb_share": ("principal",),
    "snapshot": ("at", "timezone", "every", "keep_for", "filesystem", "replica_link"),
    "worm": (),
}


def _settle_empty_selector(module):
    """End a removing task unchanged when an option that selects what to
    remove from the policy is given but empty.

    An empty string or list, blanks or 0 selects no rule, user or member:
    there is nothing to remove. It is never read as an option that is not
    given, which would remove the whole policy for a value that a template
    left empty. The task ends with one warning that says how the whole
    policy is removed.
    """
    params = module.params
    policy_type = params["policy_type"]
    if policy_type == "snapshot" and (params["filesystem"] or params["replica_link"]):
        # members are detached and no other option is looked at
        return
    for option in _REMOVAL_SELECTORS[policy_type]:
        value = params[option]
        if value is None:
            continue
        if isinstance(value, str):
            value = value.strip()
        if value:
            continue
        msg = (
            "{0} is {1} and selects nothing in policy {2}: nothing was removed.".format(
                option,
                "0" if isinstance(value, int) else "empty",
                params["name"].strip(),
            )
        )
        if policy_type != "network":
            # a network access policy cannot be removed
            msg += " To remove the whole policy leave {0} out.".format(option)
        module.warn(msg)
        module.exit_json(changed=False)


def _settle_removal(module):
    """Settle from the task alone what a removing task cannot remove.

    Called before the array is contacted, so check mode and a real run
    agree. A name that cannot be the name of one policy, account, rule or
    user ends the task unchanged with the warning of the collection: the
    array would read a comma as a list of names and ``*`` as a pattern, and
    neither may select what is removed. So does an option that selects what
    to remove from the policy and is empty, see _settle_empty_selector().
    The names that pass are kept without the blanks around them.

    A I(client) is a pattern in its own right and a I(principal) is a name
    the array resolves, so neither is checked as a name here: the rules to
    remove are picked from what the array returns. A I(client) with a quote
    is the client of no rule and would only break the filter of the read.
    """
    policy_type = module.params["policy_type"]
    names = ["name"]
    members = []
    if policy_type == "access":
        names = ["account", "name"]
        members = ["rule", "user"]
    absent_unless_one_object_name(module, names)
    _settle_empty_selector(module)
    absent_unless_one_object_name(module, members)
    for option in names + members:
        if module.params[option]:
            module.params[option] = one_object_name(module.params[option])
    if policy_type == "snapshot":
        # A member to detach is found by its name among the members of the
        # policy. The array drops an empty entry of a list of names, so a
        # member named with a stray comma is that member. A member without
        # a comma is left as it is given.
        for option in ("filesystem", "replica_link"):
            if module.params[option]:
                module.params[option] = [
                    (
                        (removed_object_name(member) or member)
                        if isinstance(member, str) and "," in member
                        else member
                    )
                    for member in module.params[option]
                ]
    if (
        policy_type in ("nfs", "smb_client", "network")
        and module.params["client"]
        and "'" in module.params["client"]
    ):
        module.exit_json(changed=False)


def _answered(module, res, what):
    """Return True when a read answered, False when the array says that what
    was asked for does not exist.

    Any other answer fails the task with the array's message, so a read the
    array refuses is neither taken for "nothing there", which would report
    ok or go on to create what may already exist, nor left to end in a
    traceback.
    """
    if res.status_code == 200:
        return True
    error = get_error_message(res)
    if "does not exist" in str(error).lower():
        return False
    _read_refused(module, res, what, error)


def _rule_filter(attribute, value):
    """Return the ``filter`` keyword of a read of the rules of a policy that
    looks for the rule whose I(attribute) is I(value), or no keyword at all.

    The filter quotes the value, and the array has no escape for a quote
    inside one: the value would end the quoted text there and the rest of it
    would be read as part of the query. A value with a quote is left out, so
    the rules of the policy are read without a filter.

    The filter narrows the answer, it never decides it: the array takes
    ``*`` in the value for a pattern and ignores letter case, so the answer
    can hold rules of other clients or principals. Every caller picks the
    rule of the task from the answer by comparing its client or principal
    with the value of the task.
    """
    if "'" in value:
        return {}
    return {"filter": "{0}='{1}'".format(attribute, value)}


def _client_filter_matches(client, wanted):
    """Return True when the REST filter client='I(wanted)' selects a rule
    whose client is I(client).

    The array compares the two without regard to case and takes ``*`` in the
    filter for any run of characters.
    """
    pattern = ".*".join(re.escape(part) for part in str(wanted).lower().split("*"))
    return re.fullmatch(pattern, str(client or "").lower()) is not None


def _client_rules_answered(module, res, getter, ctx, what):
    """Return True when the read of the rules of policy I(name) for one
    client answered, False when the policy has no rule for that client.

    I(res) is the read filtered by client. Purity//FB 4.8 can answer that
    read with 500 "Unexpected error." for an NFS export policy when no rule
    matches the filter, where it otherwise answers 200 with no items. Only
    that answer is looked into: the rules are read again without the filter
    and matched here. When none of them is a rule for the client, the policy
    has no such rule. A rule that does match shows that the filtered read
    failed for another reason, and that fails the task with the array's
    message, like every other answer that is not 200: a failed read is never
    taken for "no rule", which would add a second rule for the client or
    report a delete as done.
    """
    if res.status_code == 200:
        return True
    error = get_error_message(res)
    if "does not exist" in str(error).lower():
        return False
    if res.status_code == 500:
        unfiltered = getter(policy_names=[module.params["name"]], **ctx)
        if not _answered(module, unfiltered, what):
            return False
        if not any(
            _client_filter_matches(rule.client, module.params["client"])
            for rule in unfiltered.items
        ):
            return False
    _read_refused(module, res, what, error)


def _rule_of_client(module, rules):
    """Return the rule of I(rules) whose client is the client of the task,
    or None when the policy has no rule for that client.

    I(rules) is what a read filtered by client returned. In the filter the
    array takes ``*`` for any run of characters, so the read also returns
    rules of other clients: a client of ``*`` selects every rule of the
    policy. Only the rule of the client the task names is the rule of the
    task, never the first rule of the read. The array keeps one rule for a
    client and takes a client in another letter case for the same client,
    so the rule with the client as the task writes it comes first and the
    rule of that client in another letter case, or with blanks around it,
    second. A netgroup (``@name``) is the exception: the array keeps
    ``@Group`` and ``@group`` as the rules of two clients, so only the rule
    with the netgroup as the task writes it is the rule of the task.
    """
    client = module.params["client"]
    rules = list(rules)
    for rule in rules:
        if rule.client == client:
            return rule
    if client.strip().startswith("@"):
        return None
    for rule in rules:
        if str(rule.client or "").strip().lower() == client.strip().lower():
            return rule
    return None


def _rule_in_place(rule, before_rule):
    """Return True when I(rule) is where I(before_rule) puts it.

    A rule that is moved before rule N from further down takes index N, and
    from further up index N - 1, directly before the rule that keeps index
    N. In both places a move changes nothing, so none is sent and a task
    repeated reports no change.
    """
    index = rule.index
    return before_rule == index or (isinstance(index, int) and before_rule == index + 1)


def _rule_of_principal(module, rules, doing="change"):
    """Return the rule of I(rules) whose principal is the principal of the
    task, or None when the policy has no rule for that principal.

    I(rules) is what a read of the rules of the policy returned, filtered
    by principal or not. In the filter the array takes ``*`` for a pattern
    and ignores letter case, so the read can return rules of other
    principals. The array keeps a rule by its principal as written and so
    can hold rules for ``Everyone`` and ``everyone`` side by side: the rule
    with the principal as the task writes it comes first, and the only rule
    of that principal in another letter case second. Several rules in other
    letter cases and none as the task writes the principal: the task names
    none of them and fails, whether it is to change the rule or, with
    I(doing) set to ``remove``, to remove it.
    """
    principal = module.params["principal"]
    rules = list(rules)
    for rule in rules:
        if rule.principal == principal:
            return rule
    alike = [rule for rule in rules if same_object_name(rule.principal, principal)]
    if len(alike) > 1:
        module.fail_json(
            msg="SMB share policy {0} has {1} rules for principal {2} in "
            "other letter cases ({3}): principal must be written as the rule "
            "to {4} has it.".format(
                module.params["name"],
                len(alike),
                principal,
                ", ".join(sorted(str(rule.principal) for rule in alike)),
                doing,
            )
        )
    return alike[0] if alike else None


def _network_rule_of_task(module, rules):
    """Return the rule the task is about among I(rules), the rules of a
    network access policy for the client of the task, or None when the
    task adds a rule.

    One rule for the client is the rule of the task whatever its
    interfaces, which the task then sets. A policy can hold several rules
    for one client, each for other interfaces, as the policy the array
    comes with does for ``*``. The client alone names none of them: the
    rule of the task is then the one with exactly the I(interfaces) of the
    task, and without such a rule the task adds one. No other rule of the
    client is changed or moved. Should several rules have the client and
    the interfaces of the task, it is the one with the effect of the task,
    or else the first of them in the policy. A task without interfaces
    names none of several rules: it fails, unless every rule of the client
    is as the task wants it.
    """
    if len(rules) < 2:
        return rules[0] if rules else None
    # the array returns the rules in no fixed order
    rules = sorted(
        rules, key=lambda rule: rule.index if isinstance(rule.index, int) else 0
    )
    params = module.params
    if not params["interfaces"]:
        if not params["before_rule"] and all(
            params["effect"] in (None, rule.effect) for rule in rules
        ):
            # whichever rule the task is about, it is as the task wants it
            return rules[0]
        module.fail_json(
            msg="Network access policy {0} has {1} rules for client {2}: "
            "interfaces must say which of them to change.".format(
                params["name"], len(rules), params["client"]
            )
        )
    wanted = sorted(params["interfaces"])
    same = [rule for rule in rules if sorted(rule.interfaces or []) == wanted]
    if not same:
        return None
    if params["effect"] is not None:
        # a rule that already has the effect of the task needs no change
        for rule in same:
            if rule.effect == params["effect"]:
                return rule
    return same[0]


def _refuse_name_pattern(module):
    """Fail a task that creates, changes or copies a policy whose name
    holds a ``*``.

    Such a task is about one policy. The array reads ``*`` in a name as a
    pattern, so the policy found would be the first one the pattern
    matches and not a policy the task names. Settled from the task alone,
    before the array is contacted, so check mode and a real run agree. A
    removing task is settled by _settle_removal().
    """
    options = [("name", "policy")]
    if module.params["policy_type"] == "access":
        options.insert(0, ("account", "object store account"))
    for option, what in options:
        value = module.params[option]
        if value and "*" in value:
            module.fail_json(
                msg="{0} {1!r} is not the name of one {2}: the array reads "
                "* as a pattern.".format(option, value, what)
            )


def _refuse_principal_pattern(module):
    """Fail a task that creates or changes the rule of an SMB share policy
    for a principal that holds a ``*``.

    A principal is the name of one user or group, which the array resolves.
    It takes no ``*`` there: it refuses the rule of such a principal, and it
    never holds one, so the task can only end with that refusal. Settled
    from the task alone, before the array is contacted, so check mode fails
    as a real run does and a new policy is not created and left without its
    rule. A rename does not look at the principal, and a removing task finds
    no rule of such a principal and reports no change.
    """
    if (
        module.params["policy_type"] != "smb_share"
        or module.params["state"] != "present"
        or module.params["rename"]
    ):
        return
    principal = module.params["principal"]
    if principal and "*" in principal:
        # the principal as the task gives it: a backslash is part of a name
        module.fail_json(
            msg="principal '{0}' is not the name of one user or group: the "
            "array accepts no * in the principal of an SMB share "
            "rule.".format(principal)
        )


def _nothing_to_be_before(module, res, getter, ctx):
    """Return True when the policy has no rule at the index of
    I(before_rule) and I(before_rule) has no rule to place before another:
    the task names no client, or the rule of its client is the only rule
    of the policy.

    A new policy is created with its first rule wherever I(before_rule)
    points, and without a client it is created without a rule. When that
    task is repeated the policy holds no rule at that index, which is no
    failure as long as there is nothing to be before: the task reports no
    change. With any other rule in the policy the index must exist.

    I(res) is the answer to the read of the rule at the index. Only the
    array's "does not exist" says that the policy has no such rule: a read
    the array refused for any other reason keeps the failure, it is never
    taken for a missing rule. I(getter) reads the rules of the policy.
    """
    if "does not exist" not in str(get_error_message(res)).lower():
        return False
    if not module.params["client"]:
        return True
    res = getter(policy_names=[module.params["name"]], **ctx)
    if res.status_code != 200:
        return False
    rules = list(res.items)
    return len(rules) == 1 and _rule_of_client(module, rules) is not None


def _check_new_os_rule(module):
    """Fail unless the task holds what a new rule of an access policy needs.

    The array creates no rule without an action and a resource. Checked
    before anything is written and in check mode too, so a task for a new
    policy does not leave the policy behind without its rule.
    """
    if not module.params["actions"] or not module.params["object_resources"]:
        module.fail_json(
            msg="Parameters `actions` and `object_resources` "
            "are required to create a new rule"
        )


def _current_policy(module, res, what):
    """Return the policy I(name) from the read an update or delete function
    makes after main() has found the policy.

    A refused read fails with the array's message. So does a policy that
    was removed in the meantime, except for a removing task: there is then
    nothing left to remove and the task ends unchanged.
    """
    name = module.params["name"]
    policy = _lookup(module, res, what, name)
    if policy is None:
        if module.params["state"] == "absent":
            module.exit_json(changed=False)
        module.fail_json(
            msg="Failed to read {0} {1}. Error: the policy no longer "
            "exists.".format(what, name)
        )
    return policy


def _resolve_rename(module, what):
    """Return the new name of a rename, in the realm of the policy.

    A rename cannot move a policy into, out of or between realms, and the
    array compares the realm of the new name with the realm of the name the
    policy is addressed by as both are written. A new name without a realm
    is therefore taken as a name in the realm of the policy, a new name with
    that realm is sent with the realm as I(name) spells it, and any other
    realm is refused here, before any read or write and in check mode too.
    """
    name = module.params["name"]
    rename = module.params["rename"]
    realm = _realm_of(name)
    # the array matches names without regard to case
    if "::" in rename and _realm_of(rename).lower() != realm.lower():
        module.fail_json(
            msg="Cannot rename {0} {1} to {2}: a rename cannot move a policy "
            "into, out of or between realms.".format(what, name, rename)
        )
    if realm:
        return "{0}::{1}".format(realm, _leaf(rename))
    return rename


def _find_policies(module, getter, what, ctx, renaming):
    """Return the policy called I(name) and, for a rename, the policy that
    already has the new name. Each is None when it does not exist.

    The new name is put in the realm of the policy first, so the second
    lookup never finds a policy of the same name in another scope.
    """
    name = module.params["name"]
    if renaming:
        module.params["rename"] = _resolve_rename(module, what)
    policy = _lookup(module, getter(names=[name], **ctx), what, name)
    new_policy = None
    if renaming:
        new_policy = _lookup(
            module,
            getter(names=[module.params["rename"]], **ctx),
            what,
            module.params["rename"],
        )
    return policy, new_policy


def _rename_needed(module, what, policy, new_policy):
    """Return True when I(policy) has to be renamed, False when it already
    has the new name.

    Settled before the check-mode branch, so check mode and a real run
    agree. A missing policy whose new name exists was renamed by an earlier
    run. A rename of a policy that does not exist, or onto the name of
    another policy, fails instead of reporting ok with nothing renamed.
    """
    name = module.params["name"]
    rename = module.params["rename"]
    if policy is None:
        if new_policy is None:
            module.fail_json(
                msg="Cannot rename {0} {1} to {2}: {1} does not exist.".format(
                    what, name, rename
                )
            )
        return False
    if new_policy is None:
        return True
    policy_id = getattr(policy, "id", None)
    if policy_id is None or getattr(new_policy, "id", None) != policy_id:
        module.fail_json(
            msg="Cannot rename {0} {1} to {2}: {2} already exists.".format(
                what, name, rename
            )
        )
    # Both names are this one policy: the array matches names without regard
    # to case, and it does not rename a policy to its own name.
    if _leaf(getattr(policy, "name", None)) != _leaf(rename):
        module.fail_json(
            msg="Cannot rename {0} {1} to {2}: the new name differs from the "
            "name of the policy only in case, and the array matches names "
            "without regard to case.".format(what, name, rename)
        )
    return False


def _check_member_realms(module):
    """Fail when a snapshot policy and one of its members are in different scopes.

    The array attaches a policy in a realm only to members of that realm and
    an array-level policy only to members outside of any realm. It refuses
    any other member after a new policy was created, and check mode cannot
    foresee that, so such a member is refused before anything is read or
    written.
    """
    name = module.params["name"]
    realm = _realm_of(name)
    for option, kind in (
        ("filesystem", "File system"),
        ("replica_link", "Replica link"),
    ):
        for member in module.params[option] or []:
            # the array matches names without regard to case
            if _realm_of(member).lower() == realm.lower():
                continue
            if realm:
                reason = (
                    "a policy in realm {0} only takes members of that realm, "
                    "named {0}::<filesystem>"
                ).format(realm)
            else:
                reason = (
                    "a policy that is not in a realm only takes members "
                    "outside of any realm"
                )
            module.fail_json(
                msg="{0} {1} and snapshot policy {2} must be in the same realm, "
                "or both outside a realm: {3}.".format(kind, member, name, reason)
            )


def _require_file_system(module, blade, filesystem, ctx):
    """Fail unless I(filesystem) exists and is not destroyed."""
    res = blade.get_file_systems(names=[filesystem], destroyed=False, **ctx)
    if _lookup(module, res, "file system", filesystem) is None:
        module.fail_json(
            msg="Filesystem {0} to assign to {1} does not "
            "exist, or is deleted.".format(filesystem, module.params["name"])
        )


def _replica_link(module, blade, link, ctx):
    """Return the replica link of local file system I(link), failing when
    the file system has none."""
    res = blade.get_file_system_replica_links(local_file_system_names=[link], **ctx)
    found = _lookup(module, res, "replica link", link)
    if found is None:
        module.fail_json(
            msg="Replica link {0} to assign to {1} does not exist: the file "
            "system does not exist or has no replica link.".format(
                link, module.params["name"]
            )
        )
    return found


def _policy_members(module, res, what):
    """Return the members of a snapshot policy from a member read, failing
    with the array's message when the read is refused."""
    if res.status_code != 200:
        module.fail_json(
            msg="Failed to read the {0} of snapshot policy {1}. Error: {2}".format(
                what, module.params["name"], get_error_message(res)
            )
        )
    return list(res.items)


def _member_link(member):
    """Return the local file system name and the remote name of a replica
    link the policy is attached to.

    A replica link is identified by its local file system and its remote;
    the member reference names the local file system when no link is given.
    """
    link = getattr(member, "link", None)
    local = getattr(getattr(link, "local_file_system", None), "name", None)
    remote = getattr(getattr(link, "remote", None), "name", None)
    if not local:
        local = getattr(getattr(member, "member", None), "name", None)
    return local or "", remote


def _worm_autocommit_config(delay_on, delay_period):
    """Build the WormAutocommitConfig for the fields that are set.

    Returns None when neither field is set, so callers never send an empty
    configuration.
    """
    config = {}
    if delay_on is not None:
        config["delay_on"] = delay_on
    if delay_period is not None:
        config["delay_period"] = delay_period
    if not config:
        return None
    return WormAutocommitConfig(**config)


_WORM_RETENTIONS = ("min_retention", "max_retention", "default_retention")


def _worm_retention(module, option):
    """Return I(option), a retention period of a WORM data policy, in
    milliseconds, or None when the task does not set it.

    A malformed period fails the task with a message instead of raising."""
    period = module.params[option]
    if not period:
        return None
    try:
        return time_to_milliseconds(period)
    except TimeConversionError:
        module.fail_json(
            msg=(
                "{0} {1} is not a valid period. Valid values are weeks (w), "
                "days (d), hours (h), minutes (m) and seconds (s)".format(
                    option, period
                )
            )
        )


def _worm_autocommit_params(module):
    """Return the task's commit_mode, autocommit_delay_on and
    autocommit_delay_period (converted to milliseconds), None where unset.

    A malformed period fails the task with a message instead of raising."""
    period = module.params["autocommit_delay_period"] or None
    delay_period = None
    if period is not None:
        try:
            delay_period = time_to_milliseconds(period)
        except TimeConversionError:
            module.fail_json(
                msg=(
                    "autocommit_delay_period {0} is not a valid period. Valid "
                    "values are weeks (w), days (d), hours (h), minutes (m) "
                    "and seconds (s)".format(period)
                )
            )
    return (
        module.params["commit_mode"] or None,
        module.params["autocommit_delay_on"] or None,
        delay_period,
    )


def _check_worm_autocommit_version(module, versions):
    """Fail when a WORM autocommit option is set on an array below REST 2.29."""
    if (
        module.params["commit_mode"]
        or module.params["autocommit_delay_on"]
        or module.params["autocommit_delay_period"]
    ) and LooseVersion(WORM_AUTOCOMMIT_API_VERSION) > LooseVersion(versions):
        module.fail_json(
            msg=(
                "commit_mode, autocommit_delay_on and autocommit_delay_period "
                "require FlashBlade REST version {0} or later "
                "(Purity//FB 4.8.6)".format(WORM_AUTOCOMMIT_API_VERSION)
            )
        )


def _default(value, default):
    """Return I(default) when the task did not set I(value)."""
    return default if value is None else value


def _blank_to_none(value):
    """Treat "" (used by the task to clear a setting) the same as unset."""
    return None if value == "" else value


def _sorted_or_none(values):
    """Sorted copy of a list for order-insensitive comparison; [] is unset."""
    return sorted(values) if values else None


def _valid_os_actions(module, blade, versions):
    """Return the object store access policy rule actions this array accepts.

    The array's catalogue is authoritative; the built-in list is used only
    when the catalogue cannot be read.
    """
    if LooseVersion(OS_ACTIONS_API_VERSION) <= LooseVersion(versions):
        res = blade.get_object_store_access_policy_actions(
            **_context_kwargs(module, versions)
        )
        if res.status_code == 200:
            names = [action.name for action in res.items]
            if names:
                return names
            reason = "The array returned an empty list."
        else:
            reason = "Error: {0}".format(get_error_message(res))
        module.warn(
            "Could not read the array's access policy action list, "
            "validating against the collection's built-in list. {0}".format(reason)
        )
    return list(_OS_ACCESS_ACTIONS_FALLBACK)


def _check_os_actions(module, blade, versions):
    """Fail, naming every unknown action, unless all requested actions are valid."""
    if not module.params["actions"]:
        return
    valid = _valid_os_actions(module, blade, versions)
    unknown = [action for action in module.params["actions"] if action not in valid]
    if unknown:
        module.fail_json(
            msg="Unknown object store access policy action(s): {0}. "
            "Valid actions: {1}".format(", ".join(unknown), ", ".join(sorted(valid)))
        )


# SMB share permissions, lowest level first.
_SHARE_LEVELS = ("read", "change", "full_control")


def _share_rule_perms(current, requested):
    """Return the permissions the array stores once I(requested) is applied.

    Purity//FB keeps an SMB share rule as one access control entry: the
    permissions form the ladder read < change < full_control, every granted
    level carries the single effect of the rule and the levels above the
    highest granted one are reported as None. Setting a level grants (or
    denies) it together with every level below it. A level set to the
    opposite effect above the granted ones (``full_control=deny`` next to
    ``read``/``change`` ``allow``), or set to "", is simply not granted, like
    everything above it. Levels the task leaves unset keep their current
    value.
    """
    merged = {}
    for level in _SHARE_LEVELS:
        value = requested.get(level)
        if value is None:
            value = current.get(level)
        merged[level] = _blank_to_none(value)
    # The task's own values decide the effect; unset levels only inherit.
    effect = None
    explicit_top = -1
    for index, level in enumerate(_SHARE_LEVELS):
        value = requested.get(level)
        if value is None:
            continue
        if effect is None and value in ("allow", "deny"):
            effect = value
        if value != effect:
            break
        explicit_top = index
    if effect is None:
        for level in _SHARE_LEVELS:
            if merged[level] in ("allow", "deny"):
                effect = merged[level]
                break
    result = {}
    granted = effect is not None
    for index, level in enumerate(_SHARE_LEVELS):
        value = effect if index <= explicit_top else merged[level]
        granted = granted and value == effect
        result[level] = effect if granted else None
    return result


def _share_rule_desired(module, live_perms):
    """Permissions the task asks for, applied over I(live_perms)."""
    perms = _share_rule_perms(
        live_perms, {level: module.params[level] for level in _SHARE_LEVELS}
    )
    if not any(perms.values()):
        module.fail_json(
            msg="SMB share rule for principal {0} must allow or deny at least "
            "read; use state=absent to remove the rule".format(
                module.params["principal"]
            )
        )
    return perms


def _share_rule_top(perms):
    """Return (effect, index of the highest granted level) of a rule."""
    top = max(
        index for index, level in enumerate(_SHARE_LEVELS) if perms[level] is not None
    )
    return perms["read"], top


def _share_rule_patch(current, desired):
    """Return the one-field PATCH body that turns I(current) into I(desired).

    The array grants (or denies) a level together with every level below it
    and drops the levels above it when the effect changes, so one field is
    enough: the new top level with its effect, or "" on the level above the
    new top when the rule keeps its effect and only loses levels.
    """
    current_effect, current_top = _share_rule_top(current)
    new_effect, new_top = _share_rule_top(desired)
    if new_effect != current_effect or new_top > current_top:
        return {_SHARE_LEVELS[new_top]: new_effect}
    return {_SHARE_LEVELS[new_top + 1]: ""}


def _anon_id(value):
    """Normalise anonuid/anongid for comparison.

    The array reports the ids as integers, but a PATCH body carries them as
    strings (see _nfs_rule), so compare them as int. None and "" both mean
    "not set".
    """
    if value is None or value == "":
        return None
    return int(value)


def _nfs_rule(versions, patch=False, **fields):
    """Build the request body of an NFS export policy rule.

    The array accepts anonuid/anongid as integers on POST and reports them as
    integers, but rejects integers on PATCH ("invalid value for anonuid") and
    takes only strings there. This holds on every REST version tested (2.21
    and 2.24), so a PATCH body is always sent as a plain dict, which the SDK
    passes through unchanged, with the ids rendered as strings.

    A POST body uses the SDK's ``NfsExportPolicyRule`` from REST 2.22, where
    the model declares the ids as integers; below that the model still
    declares strings and rejects integers, so a dict with string ids is sent
    instead. Fields set to None are left out either way.
    """
    fields = {key: value for key, value in fields.items() if value is not None}
    if not patch and LooseVersion(NFS_ANON_INT_API_VERSION) <= LooseVersion(versions):
        return NfsExportPolicyRule(**fields)
    for key in ("anonuid", "anongid"):
        if key in fields:
            fields[key] = str(fields[key])
    return fields


def _nfs_rule_from_params(module, versions):
    """Build a new NFS export rule from the task.

    The array defaults are applied to any rule field the task did not set.
    """
    return _nfs_rule(
        versions,
        client=module.params["client"],
        permission=_default(module.params["permission"], "ro"),
        access=_default(module.params["access"], "root-squash"),
        anonuid=_anon_id(module.params["anonuid"]),
        anongid=_anon_id(module.params["anongid"]),
        fileid_32bit=_default(module.params["fileid_32bit"], False),
        atime=_default(module.params["atime"], True),
        secure=_default(module.params["secure"], False),
        security=_default(module.params["security"], ["sys"]),
    )


def _smb_client_rule_from_params(module, versions):
    """Build a new SMB client rule from the task.

    The array defaults are applied to any rule field the task did not set.
    """
    if LooseVersion(SMB_ENCRYPT_API_VERSION) <= LooseVersion(versions):
        return SmbClientPolicyRule(
            client=module.params["client"],
            permission=_default(module.params["permission"], "ro"),
            encryption=_default(module.params["smb_encryption"], "optional"),
        )
    return SmbClientPolicyRule(
        client=module.params["client"],
        permission=_default(module.params["permission"], "ro"),
    )


def delete_smb_share_policy(module, blade, policy=None):
    """Delete SMB Share Policy, or Rule

    If principal is provided then delete the principal rule if it exists.
    The policy is deleted under the name the array stores it by, the name of
    I(policy), the policy main() found.
    """

    changed = False
    versions = get_rest_api_version(blade)
    policy_delete = True
    if module.params["principal"]:
        policy_delete = False
        # The rules are read without a filter and the rule of the principal
        # is picked here. In a filter on the principal the array takes * for
        # a pattern, so the read could return the rule of another principal,
        # and a quote in the principal would break the filter.
        res = blade.get_smb_share_policies_rules(
            policy_names=[module.params["name"]],
            **_context_kwargs(module, versions),
        )
        rule = None
        if _answered(
            module,
            res,
            "the rules of SMB share policy {0}".format(module.params["name"]),
        ):
            # The array keeps rules whose principals differ only in letter
            # case apart. The rule to remove is the one a task that changes
            # a rule would change: the rule with the principal as written,
            # or else the only rule for it in another letter case. Several
            # such rules and none as written fails, in check mode too: the
            # task does not say which of them to remove, and removes none.
            rule = _rule_of_principal(module, res.items, "remove")
        if rule is not None:
            changed = True
            if not module.check_mode:
                # Share rule names are the principal, unique only within the
                # policy. The rule is addressed by its id: by name the array
                # does not find the rule of a policy in a realm for an
                # administrator whose access is limited to that realm.
                res = blade.delete_smb_share_policies_rules(
                    ids=[rule.id],
                    **_context_kwargs(module, versions),
                )
                if res.status_code != 200:
                    module.fail_json(
                        msg="Failed to delete rule for principal {0} in policy {1}. "
                        "Error: {2}".format(
                            module.params["principal"],
                            module.params["name"],
                            get_error_message(res),
                        )
                    )
    if policy_delete:
        changed = True
        if not module.check_mode:
            stored = _stored_name(policy, module.params["name"])
            if (
                LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
                and module.params["context"]
            ):
                res = blade.delete_smb_share_policies(
                    names=[stored],
                    context_names=[module.params["context"]],
                )
            else:
                res = blade.delete_smb_share_policies(names=[stored])
            if res.status_code != 200:
                module.fail_json(
                    msg="Failed to delete SMB share policy {0}. Error: {1}".format(
                        module.params["name"], get_error_message(res)
                    )
                )
    module.exit_json(changed=changed)


def rename_smb_share_policy(module, blade):
    """Rename SMB Share Policy"""

    changed = True
    versions = get_rest_api_version(blade)
    if not module.check_mode:
        if (
            LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
            and module.params["context"]
        ):
            res = blade.patch_smb_share_policies(
                names=[module.params["name"]],
                policy=SmbSharePolicy(name=module.params["rename"]),
                context_names=[module.params["context"]],
            )
        else:
            res = blade.patch_smb_share_policies(
                names=[module.params["name"]],
                policy=SmbSharePolicy(name=module.params["rename"]),
            )
        if res.status_code != 200:
            module.fail_json(
                msg="Failed to rename SMB share policy {0} to {1}. Error: {2}".format(
                    module.params["name"],
                    module.params["rename"],
                    get_error_message(res),
                )
            )
    module.exit_json(changed=changed)


def create_smb_share_policy(module, blade):
    """Create SMB Share Policy"""
    changed = True
    versions = get_rest_api_version(blade)
    # Checked before the policy is created, and in check mode: a new policy
    # is created with its first rule, and must not be left behind without one.
    if not module.params["principal"]:
        module.fail_json(msg="principal is required to create a new rule")
    # The permissions as the array stores them (see _share_rule_perms); the
    # raw task values can mix allow and deny, which POST rejects. A rule
    # that grants or denies nothing cannot be created, and fails here.
    perms = _share_rule_desired(module, {})
    if not module.check_mode:
        if (
            LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
            and module.params["context"]
        ):
            res = blade.post_smb_share_policies(
                names=[module.params["name"]], context_names=[module.params["context"]]
            )
        else:
            res = blade.post_smb_share_policies(names=[module.params["name"]])
        if res.status_code != 200:
            module.fail_json(
                msg="Failed to create SMB share policy {0}.Error: {1}".format(
                    module.params["name"], get_error_message(res)
                )
            )
        if not module.params["enabled"]:
            if (
                LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
                and module.params["context"]
            ):
                res = blade.patch_smb_share_policies(
                    policy=SmbSharePolicy(enabled=False),
                    names=[module.params["name"]],
                    context_names=[module.params["context"]],
                )
            else:
                res = blade.patch_smb_share_policies(
                    policy=SmbSharePolicy(enabled=False), names=[module.params["name"]]
                )
            if res.status_code != 200:
                if (
                    LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
                    and module.params["context"]
                ):
                    blade.delete_smb_share_policies(
                        names=[module.params["name"]],
                        context_names=[module.params["context"]],
                    )
                else:
                    blade.delete_smb_share_policies(names=[module.params["name"]])
                module.fail_json(
                    msg="Failed to create SMB share policy {0}.Error: {1}".format(
                        module.params["name"], get_error_message(res)
                    )
                )
        rule = SmbSharePolicyRule(
            principal=module.params["principal"],
            **{level: value for level, value in perms.items() if value},
        )
        if (
            LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
            and module.params["context"]
        ):
            res = blade.post_smb_share_policies_rules(
                policy_names=[module.params["name"]],
                rule=rule,
                context_names=[module.params["context"]],
            )
        else:
            res = blade.post_smb_share_policies_rules(
                policy_names=[module.params["name"]],
                rule=rule,
            )
        if res.status_code != 200:
            module.fail_json(
                msg="Failed to create rule for policy {0}. Error: {1}".format(
                    module.params["name"],
                    get_error_message(res),
                )
            )
    module.exit_json(changed=changed)


def update_smb_share_policy(module, blade):
    """Update SMB Share Policy Rule"""

    changed = False
    versions = get_rest_api_version(blade)
    if module.params["principal"]:
        if (
            LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
            and module.params["context"]
        ):
            current_policy_rule = blade.get_smb_share_policies_rules(
                policy_names=[module.params["name"]],
                context_names=[module.params["context"]],
                **_rule_filter("principal", module.params["principal"]),
            )
        else:
            current_policy_rule = blade.get_smb_share_policies_rules(
                policy_names=[module.params["name"]],
                **_rule_filter("principal", module.params["principal"]),
            )
        if current_policy_rule.status_code != 200:
            module.fail_json(
                msg="Failed to get SMB export policy rules for {0}. Error: {1}".format(
                    module.params["name"],
                    current_policy_rule.errors[0].message,
                )
            )
        # The rule of the principal is picked from the rules the read
        # returned, by its principal: in the filter the array takes * for a
        # pattern, so the read can return the rule of another principal.
        old_policy_rule = _rule_of_principal(module, current_policy_rule.items)
        if old_policy_rule is None:
            perms = _share_rule_desired(module, {})
            rule = SmbSharePolicyRule(
                principal=module.params["principal"],
                **{level: value for level, value in perms.items() if value},
            )
            changed = True
            if not module.check_mode:
                # Share rules are unordered; the SDK has no before_rule_name
                # for them.
                res = blade.post_smb_share_policies_rules(
                    policy_names=[module.params["name"]],
                    rule=rule,
                    **_context_kwargs(module, versions),
                )
                if res.status_code != 200:
                    module.fail_json(
                        msg="Failed to create rule for principal {0} "
                        "in policy {1}. Error: {2}".format(
                            module.params["principal"],
                            module.params["name"],
                            get_error_message(res),
                        )
                    )
        else:
            # The array reports a rule as its ladder of granted levels (see
            # _share_rule_perms), so both sides are normalised: the task's
            # full_control=deny next to read/change=allow equals the None the
            # array stores for "not granted". The principal is not part of
            # the comparison; PATCH cannot change it.
            live_perms = {
                level: getattr(old_policy_rule, level) for level in _SHARE_LEVELS
            }
            current_perms = _share_rule_perms(live_perms, {})
            new_perms = _share_rule_desired(module, live_perms)
            if new_perms != current_perms:
                changed = True
                if not module.check_mode:
                    # PATCH smb-share-policies/rules rejects `principal`
                    # ("Invalid body parameter: principal") and bodies that
                    # mix allow and deny, so send the single field that moves
                    # the ladder (see _share_rule_patch).
                    rule = SmbSharePolicyRule(
                        **_share_rule_patch(current_perms, new_perms)
                    )
                    # Share rules are unordered and carry no index: the rule
                    # is named after its principal, which is only unique
                    # within the policy, so address it by its id. By name
                    # the array does not find the rule of a policy in a realm
                    # for an administrator whose access is limited to that
                    # realm.
                    res = blade.patch_smb_share_policies_rules(
                        ids=[old_policy_rule.id],
                        rule=rule,
                        **_context_kwargs(module, versions),
                    )
                    if res.status_code != 200:
                        module.fail_json(
                            msg="Failed to update SMB share rule {0} in policy {1}. "
                            "Error: {2}".format(
                                old_policy_rule.name,
                                module.params["name"],
                                get_error_message(res),
                            )
                        )
    current_policy = _current_policy(
        module,
        blade.get_smb_share_policies(
            names=[module.params["name"]], **_context_kwargs(module, versions)
        ),
        "SMB share policy",
    )
    if current_policy.enabled != module.params["enabled"]:
        changed = True
        if not module.check_mode:
            if (
                LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
                and module.params["context"]
            ):
                res = blade.patch_smb_share_policies(
                    policy=SmbSharePolicy(enabled=module.params["enabled"]),
                    names=[module.params["name"]],
                    context_names=[module.params["context"]],
                )
            else:
                res = blade.patch_smb_share_policies(
                    policy=SmbSharePolicy(enabled=module.params["enabled"]),
                    names=[module.params["name"]],
                )
            if res.status_code != 200:
                module.fail_json(
                    msg="Failed to change state of SMB share policy {0}.Error: {1}".format(
                        module.params["name"], get_error_message(res)
                    )
                )
    module.exit_json(changed=changed)


def delete_smb_client_policy(module, blade, policy=None):
    """Delete SMB CLient Policy, or Rule

    If client is provided then delete the rules of that client, if any.
    The policy is deleted under the name the array stores it by, the name of
    I(policy), the policy main() found.
    """

    changed = False
    versions = get_rest_api_version(blade)
    policy_delete = True
    if module.params["client"]:
        policy_delete = False
        if (
            LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
            and module.params["context"]
        ):
            res = blade.get_smb_client_policies_rules(
                policy_names=[module.params["name"]],
                context_names=[module.params["context"]],
                **_rule_filter("client", module.params["client"]),
            )
        else:
            res = blade.get_smb_client_policies_rules(
                policy_names=[module.params["name"]],
                **_rule_filter("client", module.params["client"]),
            )
        rules = []
        if _client_rules_answered(
            module,
            res,
            blade.get_smb_client_policies_rules,
            _context_kwargs(module, versions),
            "the rules of SMB client policy {0}".format(module.params["name"]),
        ):
            rules = _rules_of_client(module, res)
        if rules:
            changed = True
            if not module.check_mode:
                _remove_client_rules(
                    module,
                    blade.delete_smb_client_policies_rules,
                    rules,
                    _context_kwargs(module, versions),
                )
    if policy_delete:
        changed = True
        if not module.check_mode:
            stored = _stored_name(policy, module.params["name"])
            if (
                LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
                and module.params["context"]
            ):
                res = blade.delete_smb_client_policies(
                    names=[stored],
                    context_names=[module.params["context"]],
                )
            else:
                res = blade.delete_smb_client_policies(names=[stored])
            if res.status_code != 200:
                module.fail_json(
                    msg="Failed to delete SMB client policy {0}. Error: {1}".format(
                        module.params["name"], get_error_message(res)
                    )
                )
    module.exit_json(changed=changed)


def rename_smb_client_policy(module, blade):
    """Rename SMB Client Policy"""

    changed = True
    versions = get_rest_api_version(blade)
    if not module.check_mode:
        if (
            LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
            and module.params["context"]
        ):
            res = blade.patch_smb_client_policies(
                names=[module.params["name"]],
                policy=SmbClientPolicy(name=module.params["rename"]),
                context_names=[module.params["context"]],
            )
        else:
            res = blade.patch_smb_client_policies(
                names=[module.params["name"]],
                policy=SmbClientPolicy(name=module.params["rename"]),
            )
        if res.status_code != 200:
            module.fail_json(
                msg="Failed to rename SMB client policy {0} to {1}. Error: {2}".format(
                    module.params["name"],
                    module.params["rename"],
                    get_error_message(res),
                )
            )
    module.exit_json(changed=changed)


def create_smb_client_policy(module, blade):
    """Create SMB Client Policy"""
    changed = True
    versions = get_rest_api_version(blade)
    # Checked before the policy is created, and in check mode: a new policy
    # is created with its first rule, and must not be left behind without one.
    if not module.params["client"]:
        module.fail_json(msg="client is required to create a new rule")
    if not module.check_mode:
        if (
            LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
            and module.params["context"]
        ):
            res = blade.post_smb_client_policies(
                names=[module.params["name"]], context_names=[module.params["context"]]
            )
        else:
            res = blade.post_smb_client_policies(names=[module.params["name"]])
        if res.status_code != 200:
            module.fail_json(
                msg="Failed to create SMB client policy {0}.Error: {1}".format(
                    module.params["name"], get_error_message(res)
                )
            )
        if not module.params["enabled"]:
            if (
                LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
                and module.params["context"]
            ):
                res = blade.patch_smb_client_policies(
                    policy=SmbClientPolicy(enabled=False),
                    names=[module.params["name"]],
                    context_names=[module.params["context"]],
                )
            else:
                res = blade.patch_smb_client_policies(
                    policy=SmbClientPolicy(enabled=False), names=[module.params["name"]]
                )
            if res.status_code != 200:
                if (
                    LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
                    and module.params["context"]
                ):
                    blade.delete_smb_client_policies(
                        names=[module.params["name"]],
                        context_names=[module.params["context"]],
                    )
                else:
                    blade.delete_smb_client_policies(names=[module.params["name"]])
                module.fail_json(
                    msg="Failed to create SMB client policy {0}.Error: {1}".format(
                        module.params["name"], get_error_message(res)
                    )
                )
        rule = _smb_client_rule_from_params(module, versions)
        if (
            LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
            and module.params["context"]
        ):
            res = blade.post_smb_client_policies_rules(
                policy_names=[module.params["name"]],
                rule=rule,
                context_names=[module.params["context"]],
            )
        else:
            res = blade.post_smb_client_policies_rules(
                policy_names=[module.params["name"]],
                rule=rule,
            )
        if res.status_code != 200:
            module.fail_json(
                msg="Failed to rule for policy {0}. Error: {1}".format(
                    module.params["name"],
                    get_error_message(res),
                )
            )
    module.exit_json(changed=changed)


def create_network_access_policy(module, blade):
    """Create Network Access Policy

    The FlashBlade REST API has no POST for network-access-policies (only the
    rules endpoint can be posted to), so a named policy can never be created.
    Fail clearly instead of raising an AttributeError from the SDK.
    """
    module.fail_json(
        msg="Network access policy {0} does not exist and network access "
        "policies cannot be created. Only the rules of an existing policy "
        "(normally default-network-access-policy) can be managed.".format(
            module.params["name"]
        )
    )


def create_worm_data_policy(module, blade):
    """Create WORM Data Policy"""
    changed = True
    versions = get_rest_api_version(blade)
    # What a new policy needs is checked before the check-mode branch, so
    # check mode fails for a policy a real run cannot create. The array
    # creates no WORM data policy without its three retention periods.
    retention = dict(
        (option, _worm_retention(module, option)) for option in _WORM_RETENTIONS
    )
    if None in retention.values():
        module.fail_json(
            msg="min_retention, max_retention and default_retention are "
            "required to create a WORM data policy"
        )
    commit_mode, delay_on, delay_period = _worm_autocommit_params(module)
    if not module.check_mode:
        ctx = _context_kwargs(module, versions)
        policy_kwargs = {
            "enabled": module.params["enabled"],
            "mode": "compliance",
            "min_retention": retention["min_retention"],
            "max_retention": retention["max_retention"],
            "default_retention": retention["default_retention"],
            # the array requires the lock state on creation
            "retention_lock": module.params["retention_lock"] or "unlocked",
        }
        # The autocommit fields are sent only when the task sets them, so an
        # array below REST 2.29 keeps receiving the body it accepts.
        if commit_mode:
            policy_kwargs["commit_mode"] = commit_mode
        autocommit_config = _worm_autocommit_config(delay_on, delay_period)
        if autocommit_config is not None:
            policy_kwargs["autocommit_config"] = autocommit_config
        res = blade.post_worm_data_policies(
            policy=WormDataPolicy(**policy_kwargs),
            names=[module.params["name"]],
            **ctx,
        )
        if res.status_code != 200:
            # A create the array refuses leaves nothing behind, and a policy
            # that has this name by now is not this task's to remove.
            module.fail_json(
                msg="Failed to create WORM data policy {0}.Error: {1}".format(
                    module.params["name"], get_error_message(res)
                )
            )
    module.exit_json(changed=changed)


def update_smb_client_policy(module, blade):
    """Update SMB Client Policy Rule"""

    changed = False
    versions = get_rest_api_version(blade)
    if module.params["client"]:
        if (
            LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
            and module.params["context"]
        ):
            current_policy_rule = blade.get_smb_client_policies_rules(
                policy_names=[module.params["name"]],
                context_names=[module.params["context"]],
                **_rule_filter("client", module.params["client"]),
            )
        else:
            current_policy_rule = blade.get_smb_client_policies_rules(
                policy_names=[module.params["name"]],
                **_rule_filter("client", module.params["client"]),
            )
        # The rule of the client is picked from the rules the read returned,
        # by its client: in the filter the array takes * for a pattern, so
        # the read also returns rules of other clients. Without a rule for
        # the client one is created; otherwise that rule is reconciled. A
        # lookup the array refuses fails the task (see
        # _client_rules_answered).
        old_policy_rule = None
        if _client_rules_answered(
            module,
            current_policy_rule,
            blade.get_smb_client_policies_rules,
            _context_kwargs(module, versions),
            "the rules of SMB client policy {0}".format(module.params["name"]),
        ):
            old_policy_rule = _rule_of_client(module, current_policy_rule.items)
        if old_policy_rule is None:
            rule = _smb_client_rule_from_params(module, versions)
            changed = True
            if not module.check_mode:
                if module.params["before_rule"]:
                    before_name = (
                        module.params["name"] + "." + str(module.params["before_rule"])
                    )
                    if (
                        LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
                        and module.params["context"]
                    ):
                        res = blade.post_smb_client_policies_rules(
                            policy_names=[module.params["name"]],
                            rule=rule,
                            before_rule_name=before_name,
                            context_names=[module.params["context"]],
                        )
                    else:
                        res = blade.post_smb_client_policies_rules(
                            policy_names=[module.params["name"]],
                            rule=rule,
                            before_rule_name=before_name,
                        )
                else:
                    if (
                        LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
                        and module.params["context"]
                    ):
                        res = blade.post_smb_client_policies_rules(
                            policy_names=[module.params["name"]],
                            rule=rule,
                            context_names=[module.params["context"]],
                        )
                    else:
                        res = blade.post_smb_client_policies_rules(
                            policy_names=[module.params["name"]],
                            rule=rule,
                        )
                if res.status_code != 200:
                    module.fail_json(
                        msg="Failed to create rule for client {0} "
                        "in policy {1}. Error: {2}".format(
                            module.params["client"],
                            module.params["name"],
                            get_error_message(res),
                        )
                    )
        else:
            # Fields the task did not set keep their current value.
            current_rule = {
                "client": old_policy_rule.client,
                "permission": old_policy_rule.permission,
            }
            new_rule = {
                "client": module.params["client"],
                "permission": _default(
                    module.params["permission"], current_rule["permission"]
                ),
            }
            if LooseVersion(SMB_ENCRYPT_API_VERSION) <= LooseVersion(versions):
                current_rule["encryption"] = old_policy_rule.encryption
                new_rule["encryption"] = _default(
                    module.params["smb_encryption"], current_rule["encryption"]
                )
            if current_rule != new_rule:
                changed = True
                if not module.check_mode:
                    if LooseVersion(SMB_ENCRYPT_API_VERSION) <= LooseVersion(versions):
                        rule = SmbClientPolicyRule(
                            client=new_rule["client"],
                            permission=new_rule["permission"],
                            encryption=new_rule["encryption"],
                        )
                    else:
                        rule = SmbClientPolicyRule(
                            client=new_rule["client"],
                            permission=new_rule["permission"],
                        )
                    if (
                        LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
                        and module.params["context"]
                    ):
                        res = blade.patch_smb_client_policies_rules(
                            names=[
                                module.params["name"] + "." + str(old_policy_rule.index)
                            ],
                            rule=rule,
                            context_names=[module.params["context"]],
                        )
                    else:
                        res = blade.patch_smb_client_policies_rules(
                            names=[
                                module.params["name"] + "." + str(old_policy_rule.index)
                            ],
                            rule=rule,
                        )
                    if res.status_code != 200:
                        module.fail_json(
                            msg="Failed to update SMB client rule {0}. Error: {1}".format(
                                module.params["name"]
                                + "."
                                + str(old_policy_rule.index),
                                get_error_message(res),
                            )
                        )
            if module.params["before_rule"] and not _rule_in_place(
                old_policy_rule, module.params["before_rule"]
            ):
                changed = True
                if not module.check_mode:
                    before_name = (
                        module.params["name"] + "." + str(module.params["before_rule"])
                    )
                    if (
                        LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
                        and module.params["context"]
                    ):
                        res = blade.patch_smb_client_policies_rules(
                            names=[
                                module.params["name"] + "." + str(old_policy_rule.index)
                            ],
                            rule=SmbClientPolicyRule(),
                            before_rule_name=before_name,
                            context_names=[module.params["context"]],
                        )
                    else:
                        res = blade.patch_smb_client_policies_rules(
                            names=[
                                module.params["name"] + "." + str(old_policy_rule.index)
                            ],
                            rule=SmbClientPolicyRule(),
                            before_rule_name=before_name,
                        )
                    if res.status_code != 200:
                        module.fail_json(
                            msg="Failed to move SMB client rule {0}. Error: {1}".format(
                                module.params["name"]
                                + "."
                                + str(old_policy_rule.index),
                                get_error_message(res),
                            )
                        )
    current_policy = _current_policy(
        module,
        blade.get_smb_client_policies(
            names=[module.params["name"]], **_context_kwargs(module, versions)
        ),
        "SMB client policy",
    )
    if current_policy.enabled != module.params["enabled"]:
        changed = True
        if not module.check_mode:
            if (
                LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
                and module.params["context"]
            ):
                res = blade.patch_smb_client_policies(
                    policy=SmbClientPolicy(enabled=module.params["enabled"]),
                    names=[module.params["name"]],
                    context_names=[module.params["context"]],
                )
            else:
                res = blade.patch_smb_client_policies(
                    policy=SmbClientPolicy(enabled=module.params["enabled"]),
                    names=[module.params["name"]],
                )
            if res.status_code != 200:
                module.fail_json(
                    msg="Failed to change state of SMB client policy {0}.Error: {1}".format(
                        module.params["name"], get_error_message(res)
                    )
                )
    module.exit_json(changed=changed)


def _rules_of_client(module, res):
    """Return the rules of a read filtered by I(client) whose client is the
    client of the task.

    In the filter the array takes ``*`` for any run of characters, so the
    read also returns rules of other clients: a client of ``**`` selects
    the rule of ``*``. Only a rule of the client the task names is removed,
    and every such rule is.
    """
    return _last_rule_first(
        rule for rule in list(res.items) if rule.client == module.params["client"]
    )


def _last_rule_first(rules):
    """Return client rules in the order to remove them: highest index first.

    A client rule is named after its policy and its index, and the array
    renames the rules behind a rule that is removed. Removed from the end,
    every rule still has the name it was read with when its turn comes.
    """

    def index(rule):
        value = getattr(rule, "index", None)
        return value if isinstance(value, int) else 0

    return sorted(rules, key=index, reverse=True)


def _remove_client_rules(module, deleter, rules, ctx):
    """Remove the client rules I(rules), in the order given, with I(deleter).

    When the array refuses one of several rules, the failure names the rule
    and says which rules were removed before it and which were not, so the
    state the policy is left in is known.
    """
    removed = []
    for position, rule in enumerate(rules):
        res = deleter(names=[rule.name], **ctx)
        if res.status_code != 200:
            msg = (
                "Failed to delete rule for client {0} in policy {1}. Error: {2}".format(
                    module.params["client"],
                    module.params["name"],
                    get_error_message(res),
                )
            )
            if len(rules) > 1:
                msg += " (rule {0} was refused; removed before it: {1}; not removed: {2})".format(
                    rule.name,
                    ", ".join(removed) or "none",
                    ", ".join(left.name for left in rules[position:]),
                )
            module.fail_json(msg=msg)
        removed.append(rule.name)


def delete_nfs_policy(module, blade, policy=None):
    """Delete NFS Export Policy, or Rule

    If client is provided then delete the rules of that client, if any.
    The policy is deleted under the name the array stores it by, the name of
    I(policy), the policy main() found.
    """

    changed = False
    versions = get_rest_api_version(blade)
    policy_delete = True
    if module.params["client"]:
        policy_delete = False
        if (
            LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
            and module.params["context"]
        ):
            res = blade.get_nfs_export_policies_rules(
                policy_names=[module.params["name"]],
                context_names=[module.params["context"]],
                **_rule_filter("client", module.params["client"]),
            )
        else:
            res = blade.get_nfs_export_policies_rules(
                policy_names=[module.params["name"]],
                **_rule_filter("client", module.params["client"]),
            )
        rules = []
        if _client_rules_answered(
            module,
            res,
            blade.get_nfs_export_policies_rules,
            _context_kwargs(module, versions),
            "the rules of NFS export policy {0}".format(module.params["name"]),
        ):
            rules = _rules_of_client(module, res)
        if rules:
            changed = True
            if not module.check_mode:
                _remove_client_rules(
                    module,
                    blade.delete_nfs_export_policies_rules,
                    rules,
                    _context_kwargs(module, versions),
                )
    if policy_delete:
        changed = True
        if not module.check_mode:
            stored = _stored_name(policy, module.params["name"])
            if (
                LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
                and module.params["context"]
            ):
                res = blade.delete_nfs_export_policies(
                    names=[stored],
                    context_names=[module.params["context"]],
                )
            else:
                res = blade.delete_nfs_export_policies(names=[stored])
            if res.status_code != 200:
                module.fail_json(
                    msg="Failed to delete export policy {0}. Error: {1}".format(
                        module.params["name"], get_error_message(res)
                    )
                )
    module.exit_json(changed=changed)


def _network_rules_for_client(blade, module):
    """Return the rules of the network access policy that match I(client).

    The filter is applied client-side as well: a client of ``*`` is a
    wildcard to the REST filter and would otherwise match every rule.
    """
    res = blade.get_network_access_policies_rules(
        policy_names=[module.params["name"]],
        **_rule_filter("client", module.params["client"]),
    )
    if not _client_rules_answered(
        module,
        res,
        blade.get_network_access_policies_rules,
        {},
        "the rules of network access policy {0}".format(module.params["name"]),
    ):
        return []
    return [rule for rule in list(res.items) if rule.client == module.params["client"]]


def update_network_access_policy(module, blade):
    """Update Network Access Policy Rule

    The network-access-policies endpoints take no fleet context, so no
    context_names is passed here.
    """

    changed = False
    if module.params["client"]:
        old_policy_rule = _network_rule_of_task(
            module, _network_rules_for_client(blade, module)
        )
        if old_policy_rule is None:
            rule = NetworkAccessPolicyRule(
                client=module.params["client"],
                effect=_default(module.params["effect"], "allow"),
                interfaces=module.params["interfaces"],
            )
            changed = True
            if not module.check_mode:
                post_kwargs = {}
                if module.params["before_rule"]:
                    post_kwargs["before_rule_name"] = (
                        module.params["name"] + "." + str(module.params["before_rule"])
                    )
                res = blade.post_network_access_policies_rules(
                    policy_names=[module.params["name"]], rule=rule, **post_kwargs
                )
                if res.status_code != 200:
                    module.fail_json(
                        msg="Failed to create rule for client {0} "
                        "in policy {1}. Error: {2}".format(
                            module.params["client"],
                            module.params["name"],
                            get_error_message(res),
                        )
                    )
        else:
            rule_name = module.params["name"] + "." + str(old_policy_rule.index)
            # Fields the task did not set keep their current value. Interface
            # lists are compared order-insensitively.
            current_rule = {
                "effect": old_policy_rule.effect,
                "interfaces": sorted(old_policy_rule.interfaces or []),
            }
            new_rule = {
                "effect": _default(module.params["effect"], current_rule["effect"]),
                "interfaces": (
                    sorted(module.params["interfaces"])
                    if module.params["interfaces"]
                    else current_rule["interfaces"]
                ),
            }
            if current_rule != new_rule:
                changed = True
                if not module.check_mode:
                    rule = NetworkAccessPolicyRule(
                        client=module.params["client"],
                        effect=new_rule["effect"],
                        interfaces=new_rule["interfaces"],
                    )
                    res = blade.patch_network_access_policies_rules(
                        names=[rule_name], rule=rule
                    )
                    if res.status_code != 200:
                        module.fail_json(
                            msg="Failed to update network access client rule {0}. "
                            "Error: {1}".format(rule_name, get_error_message(res))
                        )
            if module.params["before_rule"] and not _rule_in_place(
                old_policy_rule, module.params["before_rule"]
            ):
                changed = True
                if not module.check_mode:
                    before_name = (
                        module.params["name"] + "." + str(module.params["before_rule"])
                    )
                    res = blade.patch_network_access_policies_rules(
                        names=[rule_name],
                        rule=NetworkAccessPolicyRule(),
                        before_rule_name=before_name,
                    )
                    if res.status_code != 200:
                        module.fail_json(
                            msg="Failed to move network access client rule {0}. "
                            "Error: {1}".format(rule_name, get_error_message(res))
                        )
    current_policy = _current_policy(
        module,
        blade.get_network_access_policies(names=[module.params["name"]]),
        "network access policy",
    )
    if current_policy.enabled != module.params["enabled"]:
        changed = True
        if not module.check_mode:
            res = blade.patch_network_access_policies(
                policy=NetworkAccessPolicy(enabled=module.params["enabled"]),
                names=[module.params["name"]],
            )
            if res.status_code != 200:
                module.fail_json(
                    msg="Failed to change state of network access policy {0}."
                    "Error: {1}".format(module.params["name"], get_error_message(res))
                )
    module.exit_json(changed=changed)


def delete_network_access_policy(module, blade):
    """Delete Network Access Policy Rule

    If client is provided then delete the client rule if it exists. The REST
    API has no DELETE for network-access-policies themselves, so a whole
    policy delete is refused.
    """

    changed = False
    if not module.params["client"]:
        module.fail_json(
            msg="Network access policies cannot be deleted. Specify `client` "
            "to delete a rule from policy {0}.".format(module.params["name"])
        )
    rules = _last_rule_first(_network_rules_for_client(blade, module))
    if rules:
        changed = True
        if not module.check_mode:
            _remove_client_rules(
                module, blade.delete_network_access_policies_rules, rules, {}
            )
    module.exit_json(changed=changed)


def delete_worm_data_policy(module, blade, policy=None):
    """Delete WORM data Policy

    The policy is deleted under the name the array stores it by, the name of
    I(policy), the policy main() found.
    """

    changed = True
    versions = get_rest_api_version(blade)
    if not module.check_mode:
        stored = _stored_name(policy, module.params["name"])
        if (
            LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
            and module.params["context"]
        ):
            res = blade.delete_worm_data_policies(
                names=[stored], context_names=[module.params["context"]]
            )
        else:
            res = blade.delete_worm_data_policies(names=[stored])
        if res.status_code != 200:
            module.fail_json(
                msg="Failed to delete WORM data policy {0}. Error: {1}".format(
                    module.params["name"], get_error_message(res)
                )
            )
    module.exit_json(changed=changed)


def rename_worm_data_policy(module):
    """Rename WORM Data Policy"""

    changed = False
    module.warn("Renaming of WORM Data policies is not supported")
    module.exit_json(changed=changed)


def rename_network_access_policy(module, blade):
    """Rename Network Access Policy"""

    changed = True
    if not module.check_mode:
        res = blade.patch_network_access_policies(
            names=[module.params["name"]],
            policy=NetworkAccessPolicy(name=module.params["rename"]),
        )
        if res.status_code != 200:
            module.fail_json(
                msg="Failed to rename network access policy {0} to {1}. Error: {2}".format(
                    module.params["name"],
                    module.params["rename"],
                    get_error_message(res),
                )
            )
    module.exit_json(changed=changed)


def rename_nfs_policy(module, blade):
    """Rename NFS Export Policy"""

    changed = True
    versions = get_rest_api_version(blade)
    if not module.check_mode:
        if (
            LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
            and module.params["context"]
        ):
            res = blade.patch_nfs_export_policies(
                names=[module.params["name"]],
                policy=NfsExportPolicy(name=module.params["rename"]),
                context_names=[module.params["context"]],
            )
        else:
            res = blade.patch_nfs_export_policies(
                names=[module.params["name"]],
                policy=NfsExportPolicy(name=module.params["rename"]),
            )
        if res.status_code != 200:
            module.fail_json(
                msg="Failed to rename NFS export policy {0} to {1}. Error: {2}".format(
                    module.params["name"],
                    module.params["rename"],
                    get_error_message(res),
                )
            )
    module.exit_json(changed=changed)


def update_worm_data_policy(module, blade):
    """Update WORM data policy"""

    changed = False
    versions = get_rest_api_version(blade)
    ctx = _context_kwargs(module, versions)
    current_policy_config = _current_policy(
        module,
        blade.get_worm_data_policies(names=[module.params["name"]], **ctx),
        "WORM data policy",
    )
    # commit_mode and the autocommit configuration exist from REST 2.29; a
    # policy read from an older array has neither attribute.
    current_autocommit = getattr(current_policy_config, "autocommit_config", None)
    current_policy = {
        "default_retention": current_policy_config.default_retention,
        "enabled": current_policy_config.enabled,
        "max_retention": current_policy_config.max_retention,
        "min_retention": current_policy_config.min_retention,
        "retention_lock": current_policy_config.retention_lock,
        "commit_mode": getattr(current_policy_config, "commit_mode", None),
        "autocommit_delay_on": getattr(current_autocommit, "delay_on", None),
        "autocommit_delay_period": getattr(current_autocommit, "delay_period", None),
    }
    new_policy = dict(current_policy)
    if module.params["enabled"] != current_policy["enabled"]:
        new_policy["enabled"] = module.params["enabled"]
    if (
        module.params["retention_lock"]
        and module.params["retention_lock"] != current_policy["retention_lock"]
    ):
        new_policy["retention_lock"] = module.params["retention_lock"]
    for option in _WORM_RETENTIONS:
        period = _worm_retention(module, option)
        if period is not None and period != current_policy[option]:
            new_policy[option] = period
    commit_mode, delay_on, delay_period = _worm_autocommit_params(module)
    if commit_mode and commit_mode != current_policy["commit_mode"]:
        new_policy["commit_mode"] = commit_mode
    if delay_on and delay_on != current_policy["autocommit_delay_on"]:
        new_policy["autocommit_delay_on"] = delay_on
    if delay_period and delay_period != current_policy["autocommit_delay_period"]:
        new_policy["autocommit_delay_period"] = delay_period
    if new_policy != current_policy:
        changed = True
        if not module.check_mode:
            policy_kwargs = {
                "enabled": new_policy["enabled"],
                "retention_lock": new_policy["retention_lock"],
                "min_retention": new_policy["min_retention"],
                "max_retention": new_policy["max_retention"],
                "default_retention": new_policy["default_retention"],
            }
            # The autocommit fields are sent only when they change; the
            # configuration goes as a whole so the unchanged field keeps its
            # current value.
            if new_policy["commit_mode"] != current_policy["commit_mode"]:
                policy_kwargs["commit_mode"] = new_policy["commit_mode"]
            if (
                new_policy["autocommit_delay_on"]
                != current_policy["autocommit_delay_on"]
                or new_policy["autocommit_delay_period"]
                != current_policy["autocommit_delay_period"]
            ):
                policy_kwargs["autocommit_config"] = _worm_autocommit_config(
                    new_policy["autocommit_delay_on"],
                    new_policy["autocommit_delay_period"],
                )
            res = blade.patch_worm_data_policies(
                names=[module.params["name"]],
                policy=WormDataPolicy(**policy_kwargs),
                **ctx,
            )
            if res.status_code != 200:
                module.fail_json(
                    msg="Failed to update WORM data policy {0}. Error: {1}".format(
                        module.params["name"],
                        get_error_message(res),
                    )
                )
    module.exit_json(changed=changed)


def update_nfs_policy(module, blade):
    """Update NFS Export Policy Rule"""

    changed = False
    versions = get_rest_api_version(blade)
    if module.params["client"]:
        if (
            LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
            and module.params["context"]
        ):
            current_policy_rule = blade.get_nfs_export_policies_rules(
                policy_names=[module.params["name"]],
                context_names=[module.params["context"]],
                **_rule_filter("client", module.params["client"]),
            )
        else:
            current_policy_rule = blade.get_nfs_export_policies_rules(
                policy_names=[module.params["name"]],
                **_rule_filter("client", module.params["client"]),
            )
        # The rule of the client is picked from the rules the read returned,
        # by its client: in the filter the array takes * for a pattern, so
        # the read also returns rules of other clients. Without a rule for
        # the client one is created; otherwise that rule is reconciled. A
        # lookup the array refuses fails the task (see
        # _client_rules_answered).
        old_policy_rule = None
        if _client_rules_answered(
            module,
            current_policy_rule,
            blade.get_nfs_export_policies_rules,
            _context_kwargs(module, versions),
            "the rules of NFS export policy {0}".format(module.params["name"]),
        ):
            old_policy_rule = _rule_of_client(module, current_policy_rule.items)
        if old_policy_rule is None:
            rule = _nfs_rule_from_params(module, versions)
            changed = True
            if not module.check_mode:
                if module.params["before_rule"]:
                    before_name = (
                        module.params["name"] + "." + str(module.params["before_rule"])
                    )
                    if (
                        LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
                        and module.params["context"]
                    ):
                        res = blade.post_nfs_export_policies_rules(
                            policy_names=[module.params["name"]],
                            rule=rule,
                            before_rule_name=before_name,
                            context_names=[module.params["context"]],
                        )
                    else:
                        res = blade.post_nfs_export_policies_rules(
                            policy_names=[module.params["name"]],
                            rule=rule,
                            before_rule_name=before_name,
                        )
                else:
                    if (
                        LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
                        and module.params["context"]
                    ):
                        res = blade.post_nfs_export_policies_rules(
                            policy_names=[module.params["name"]],
                            rule=rule,
                            context_names=[module.params["context"]],
                        )
                    else:
                        res = blade.post_nfs_export_policies_rules(
                            policy_names=[module.params["name"]],
                            rule=rule,
                        )
                if res.status_code != 200:
                    module.fail_json(
                        msg="Failed to create rule for client {0} "
                        "in export policy {1}. Error: {2}".format(
                            module.params["client"],
                            module.params["name"],
                            get_error_message(res),
                        )
                    )
        else:
            # Fields the task did not set keep their current value. The
            # anon ids are compared as int (the PATCH body renders them
            # as strings, see _nfs_rule) and security is compared
            # order-insensitively but sent in the order it is stored,
            # since NFS clients can treat sec= order as a preference.
            current_rule = {
                "access": getattr(old_policy_rule, "access", None),
                "anongid": _anon_id(getattr(old_policy_rule, "anongid", None)),
                "anonuid": _anon_id(getattr(old_policy_rule, "anonuid", None)),
                "atime": old_policy_rule.atime,
                "client": old_policy_rule.client,
                "fileid_32bit": old_policy_rule.fileid_32bit,
                "permission": old_policy_rule.permission,
                "secure": old_policy_rule.secure,
                "security": sorted(old_policy_rule.security or []),
            }
            new_rule = {
                "access": _default(module.params["access"], current_rule["access"]),
                "anongid": _default(
                    _anon_id(module.params["anongid"]), current_rule["anongid"]
                ),
                "anonuid": _default(
                    _anon_id(module.params["anonuid"]), current_rule["anonuid"]
                ),
                "atime": _default(module.params["atime"], current_rule["atime"]),
                "client": module.params["client"],
                "fileid_32bit": _default(
                    module.params["fileid_32bit"], current_rule["fileid_32bit"]
                ),
                "permission": _default(
                    module.params["permission"], current_rule["permission"]
                ),
                "secure": _default(module.params["secure"], current_rule["secure"]),
                "security": (
                    sorted(module.params["security"])
                    if module.params["security"]
                    else current_rule["security"]
                ),
            }
            if current_rule != new_rule:
                changed = True
                if not module.check_mode:
                    if module.params["security"]:
                        new_rule["security"] = module.params["security"]
                    else:
                        new_rule["security"] = old_policy_rule.security
                    rule = _nfs_rule(versions, patch=True, **new_rule)
                    if (
                        LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
                        and module.params["context"]
                    ):
                        res = blade.patch_nfs_export_policies_rules(
                            names=[
                                module.params["name"] + "." + str(old_policy_rule.index)
                            ],
                            rule=rule,
                            context_names=[module.params["context"]],
                        )
                    else:
                        res = blade.patch_nfs_export_policies_rules(
                            names=[
                                module.params["name"] + "." + str(old_policy_rule.index)
                            ],
                            rule=rule,
                        )
                    if res.status_code != 200:
                        module.fail_json(
                            msg="Failed to update NFS export rule {0}. Error: {1}".format(
                                module.params["name"]
                                + "."
                                + str(old_policy_rule.index),
                                get_error_message(res),
                            )
                        )
            if module.params["before_rule"] and not _rule_in_place(
                old_policy_rule, module.params["before_rule"]
            ):
                changed = True
                if not module.check_mode:
                    before_name = (
                        module.params["name"] + "." + str(module.params["before_rule"])
                    )
                    if (
                        LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
                        and module.params["context"]
                    ):
                        res = blade.patch_nfs_export_policies_rules(
                            names=[
                                module.params["name"] + "." + str(old_policy_rule.index)
                            ],
                            rule=_nfs_rule(versions),
                            before_rule_name=before_name,
                            context_names=[module.params["context"]],
                        )
                    else:
                        res = blade.patch_nfs_export_policies_rules(
                            names=[
                                module.params["name"] + "." + str(old_policy_rule.index)
                            ],
                            rule=_nfs_rule(versions),
                            before_rule_name=before_name,
                        )
                    if res.status_code != 200:
                        module.fail_json(
                            msg="Failed to move NFS export rule {0}. Error: {1}".format(
                                module.params["name"]
                                + "."
                                + str(old_policy_rule.index),
                                get_error_message(res),
                            )
                        )
    current_policy = _current_policy(
        module,
        blade.get_nfs_export_policies(
            names=[module.params["name"]], **_context_kwargs(module, versions)
        ),
        "NFS export policy",
    )
    if current_policy.enabled != module.params["enabled"]:
        changed = True
        if not module.check_mode:
            if (
                LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
                and module.params["context"]
            ):
                res = blade.patch_nfs_export_policies(
                    policy=NfsExportPolicy(enabled=module.params["enabled"]),
                    names=[module.params["name"]],
                    context_names=[module.params["context"]],
                )
            else:
                res = blade.patch_nfs_export_policies(
                    policy=NfsExportPolicy(enabled=module.params["enabled"]),
                    names=[module.params["name"]],
                )
            if res.status_code != 200:
                module.fail_json(
                    msg="Failed to change state of nfs export policy {0}.Error: {1}".format(
                        module.params["name"], get_error_message(res)
                    )
                )
    module.exit_json(changed=changed)


def create_nfs_policy(module, blade):
    """Create NFS Export Policy"""
    changed = True
    versions = get_rest_api_version(blade)
    if not module.check_mode:
        if (
            LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
            and module.params["context"]
        ):
            res = blade.post_nfs_export_policies(
                names=[module.params["name"]], context_names=[module.params["context"]]
            )
        else:
            res = blade.post_nfs_export_policies(names=[module.params["name"]])
        if res.status_code != 200:
            module.fail_json(
                msg="Failed to create nfs export policy {0}.Error: {1}".format(
                    module.params["name"], get_error_message(res)
                )
            )
        if not module.params["enabled"]:
            if (
                LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
                and module.params["context"]
            ):
                res = blade.patch_nfs_export_policies(
                    policy=NfsExportPolicy(enabled=False),
                    names=[module.params["name"]],
                    context_names=[module.params["context"]],
                )
            else:
                res = blade.patch_nfs_export_policies(
                    policy=NfsExportPolicy(enabled=False), names=[module.params["name"]]
                )
            if res.status_code != 200:
                if (
                    LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
                    and module.params["context"]
                ):
                    blade.delete_nfs_export_policies(
                        names=[module.params["name"]],
                        context_names=[module.params["context"]],
                    )
                else:
                    blade.delete_nfs_export_policies(names=[module.params["name"]])
                module.fail_json(
                    msg="Failed to create nfs export policy {0}.Error: {1}".format(
                        module.params["name"], get_error_message(res)
                    )
                )
        if module.params["client"]:
            rule = _nfs_rule_from_params(module, versions)
            if (
                LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
                and module.params["context"]
            ):
                res = blade.post_nfs_export_policies_rules(
                    policy_names=[module.params["name"]],
                    rule=rule,
                    context_names=[module.params["context"]],
                )
            else:
                res = blade.post_nfs_export_policies_rules(
                    policy_names=[module.params["name"]],
                    rule=rule,
                )
            if res.status_code != 200:
                module.fail_json(
                    msg="Failed to rule for policy {0}. Error: {1}".format(
                        module.params["name"],
                        get_error_message(res),
                    )
                )
    module.exit_json(changed=changed)


def delete_os_policy(module, blade, policy=None, user_exists=True):
    """Delete Object Store Access Policy, Rule, or User

    If rule is provided then delete the rule if it exists.
    If user is provided then remove grant from user if granted.
    If no user or rule provided delete the whole policy.
    Cannot delete a policy with attached users, so delete all users
    if the force_delete option is selected.

    The policy, a rule and a user are removed under the names the array
    stores them by: I(policy) is the policy main() found. I(user_exists) is
    False when main() found that the user of the task does not exist, so
    there is no grant to remove.
    """

    changed = False
    versions = get_rest_api_version(blade)
    policy_name = module.params["account"] + "/" + module.params["name"]
    stored_policy = _stored_name(policy, policy_name)
    policy_delete = True
    if module.params["rule"]:
        policy_delete = False
        if (
            LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
            and module.params["context"]
        ):
            res = blade.get_object_store_access_policies_rules(
                policy_names=[policy_name],
                names=[module.params["rule"]],
                context_names=[module.params["context"]],
            )
        else:
            res = blade.get_object_store_access_policies_rules(
                policy_names=[policy_name], names=[module.params["rule"]]
            )
        rules = []
        if _answered(
            module,
            res,
            "rule {0} of policy {1}".format(module.params["rule"], policy_name),
        ):
            rules = list(res.items)
        if rules:
            changed = True
            if not module.check_mode:
                stored_rule = _stored_name(rules[0], module.params["rule"])
                if (
                    LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
                    and module.params["context"]
                ):
                    res = blade.delete_object_store_access_policies_rules(
                        policy_names=[stored_policy],
                        names=[stored_rule],
                        context_names=[module.params["context"]],
                    )
                else:
                    res = blade.delete_object_store_access_policies_rules(
                        policy_names=[stored_policy], names=[stored_rule]
                    )
                if res.status_code != 200:
                    module.fail_json(
                        msg="Failed to delete users from policy {0}. Error: {1} - {2}".format(
                            policy_name, res.errors[0].context, get_error_message(res)
                        )
                    )

    if module.params["user"]:
        member_name = module.params["account"] + "/" + module.params["user"]
        policy_delete = False
        members = []
        if user_exists:
            if (
                LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
                and module.params["context"]
            ):
                res = blade.get_object_store_access_policies_object_store_users(
                    policy_names=[policy_name],
                    member_names=[member_name],
                    context_names=[module.params["context"]],
                )
            else:
                res = blade.get_object_store_access_policies_object_store_users(
                    policy_names=[policy_name], member_names=[member_name]
                )
            if _answered(
                module,
                res,
                "user {0} of policy {1}".format(member_name, policy_name),
            ):
                members = list(res.items)
        if members:
            changed = True
            if not module.check_mode:
                stored_member = _stored_name(
                    getattr(members[0], "member", None), member_name
                )
                if (
                    LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
                    and module.params["context"]
                ):
                    res = blade.delete_object_store_access_policies_object_store_users(
                        policy_names=[stored_policy],
                        member_names=[stored_member],
                        context_names=[module.params["context"]],
                    )
                else:
                    res = blade.delete_object_store_access_policies_object_store_users(
                        policy_names=[stored_policy], member_names=[stored_member]
                    )
                if res.status_code != 200:
                    module.fail_json(
                        msg="Failed to delete users from policy {0}. Error: {1} - {2}".format(
                            policy_name, res.errors[0].context, get_error_message(res)
                        )
                    )

    if policy_delete:
        if module.params["account"].lower() == "pure:policy":
            module.fail_json(msg="System-Wide policies cannot be deleted.")
        res = blade.get_object_store_access_policies_object_store_users(
            policy_names=[policy_name], **_context_kwargs(module, versions)
        )
        policy_users = []
        if _answered(module, res, "the users of policy {0}".format(policy_name)):
            policy_users = list(res.items)
        if len(policy_users) == 0:
            changed = True
            if not module.check_mode:
                if (
                    LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
                    and module.params["context"]
                ):
                    res = blade.delete_object_store_access_policies(
                        names=[stored_policy], context_names=[module.params["context"]]
                    )
                else:
                    res = blade.delete_object_store_access_policies(
                        names=[stored_policy]
                    )
                if res.status_code != 200:
                    module.fail_json(
                        msg="Failed to delete policy {0}. Error: {1}".format(
                            policy_name, get_error_message(res)
                        )
                    )
        else:
            if module.params["force_delete"]:
                changed = True
                if not module.check_mode:
                    for user in policy_users:
                        if (
                            LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
                            and module.params["context"]
                        ):
                            res = blade.delete_object_store_access_policies_object_store_users(
                                member_names=[user.member.name],
                                policy_names=[stored_policy],
                                context_names=[module.params["context"]],
                            )
                        else:
                            res = blade.delete_object_store_access_policies_object_store_users(
                                member_names=[user.member.name],
                                policy_names=[stored_policy],
                            )
                        if res.status_code != 200:
                            module.fail_json(
                                msg="Failed to delete user {0} from policy {1}, "
                                "Error: {2}".format(
                                    user.member,
                                    policy_name,
                                    get_error_message(res),
                                )
                            )
                    if (
                        LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
                        and module.params["context"]
                    ):
                        res = blade.delete_object_store_access_policies(
                            names=[stored_policy],
                            context_names=[module.params["context"]],
                        )
                    else:
                        res = blade.delete_object_store_access_policies(
                            names=[stored_policy]
                        )
                    if res.status_code != 200:
                        module.fail_json(
                            msg="Failed to delete policy {0}. Error: {1}".format(
                                policy_name, get_error_message(res)
                            )
                        )
            else:
                module.fail_json(
                    msg="Policy {0} cannot be deleted with connected users".format(
                        policy_name
                    )
                )
    module.exit_json(changed=changed)


def create_os_policy(module, blade):
    """Create Object Store Access Policy"""
    changed = True
    policy_name = module.params["account"] + "/" + module.params["name"]
    versions = get_rest_api_version(blade)
    if module.params["rule"]:
        _check_new_os_rule(module)
    if not module.check_mode:
        if (
            LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
            and module.params["context"]
        ):
            res = blade.post_object_store_access_policies(
                names=[policy_name],
                policy=ObjectStoreAccessPolicyPost(description=module.params["desc"]),
                context_names=[module.params["context"]],
            )
        else:
            res = blade.post_object_store_access_policies(
                names=[policy_name],
                policy=ObjectStoreAccessPolicyPost(description=module.params["desc"]),
            )
        if res.status_code != 200:
            module.fail_json(
                msg="Failed to create access policy {0}. Error: {1}".format(
                    policy_name, get_error_message(res)
                )
            )
        if module.params["rule"]:
            conditions = PolicyRuleObjectAccessCondition(
                source_ips=module.params["source_ips"],
                s3_delimiters=module.params["s3_delimiters"],
                s3_prefixes=module.params["s3_prefixes"],
            )
            if LooseVersion(SMB_ENCRYPT_API_VERSION) <= LooseVersion(versions):
                rule = PolicyRuleObjectAccessPost(
                    actions=module.params["actions"],
                    resources=module.params["object_resources"],
                    conditions=conditions,
                    effect=_default(module.params["effect"], "allow"),
                )
            else:
                rule = PolicyRuleObjectAccessPost(
                    actions=module.params["actions"],
                    resources=module.params["object_resources"],
                    conditions=conditions,
                )
            if (
                LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
                and module.params["context"]
            ):
                res = blade.post_object_store_access_policies_rules(
                    policy_names=policy_name,
                    names=[module.params["rule"]],
                    enforce_action_restrictions=module.params["ignore_enforcement"],
                    rule=rule,
                    context_names=[module.params["context"]],
                )
            else:
                res = blade.post_object_store_access_policies_rules(
                    policy_names=policy_name,
                    names=[module.params["rule"]],
                    enforce_action_restrictions=module.params["ignore_enforcement"],
                    rule=rule,
                )
            if res.status_code != 200:
                module.fail_json(
                    msg="Failed to create rule {0} to policy {1}. Error: {2}".format(
                        module.params["rule"], policy_name, get_error_message(res)
                    )
                )
        if module.params["user"]:
            member_name = module.params["account"] + "/" + module.params["user"]
            if (
                LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
                and module.params["context"]
            ):
                res = blade.post_object_store_access_policies_object_store_users(
                    member_names=[member_name],
                    policy_names=[policy_name],
                    context_names=[module.params["context"]],
                )
            else:
                res = blade.post_object_store_access_policies_object_store_users(
                    member_names=[member_name], policy_names=[policy_name]
                )
            if res.status_code != 200:
                module.fail_json(
                    msg="Failed to add users to policy {0}. Error: {1} - {2}".format(
                        policy_name, res.errors[0].context, get_error_message(res)
                    )
                )
    module.exit_json(changed=changed)


def update_os_policy(module, blade):
    """Update Object Store Access Policy"""
    changed = False
    versions = get_rest_api_version(blade)
    policy_name = module.params["account"] + "/" + module.params["name"]
    if module.params["rule"]:
        if (
            LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
            and module.params["context"]
        ):
            current_policy_rule = blade.get_object_store_access_policies_rules(
                policy_names=[policy_name],
                names=[module.params["rule"]],
                context_names=[module.params["context"]],
            )
        else:
            current_policy_rule = blade.get_object_store_access_policies_rules(
                policy_names=[policy_name], names=[module.params["rule"]]
            )
        if not _answered(
            module,
            current_policy_rule,
            "rule {0} of policy {1}".format(module.params["rule"], policy_name),
        ):
            _check_new_os_rule(module)
            changed = True
            if not module.check_mode:
                conditions = PolicyRuleObjectAccessCondition(
                    source_ips=module.params["source_ips"],
                    s3_delimiters=module.params["s3_delimiters"],
                    s3_prefixes=module.params["s3_prefixes"],
                )
                rule_kwargs = {
                    "actions": module.params["actions"],
                    "resources": module.params["object_resources"],
                    "conditions": conditions,
                }
                if LooseVersion(SMB_ENCRYPT_API_VERSION) <= LooseVersion(versions):
                    rule_kwargs["effect"] = _default(module.params["effect"], "allow")
                rule = PolicyRuleObjectAccessPost(**rule_kwargs)
                if (
                    LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
                    and module.params["context"]
                ):
                    res = blade.post_object_store_access_policies_rules(
                        policy_names=policy_name,
                        names=[module.params["rule"]],
                        enforce_action_restrictions=module.params["ignore_enforcement"],
                        rule=rule,
                        context_names=[module.params["context"]],
                    )
                else:
                    res = blade.post_object_store_access_policies_rules(
                        policy_names=policy_name,
                        names=[module.params["rule"]],
                        enforce_action_restrictions=module.params["ignore_enforcement"],
                        rule=rule,
                    )
                if res.status_code != 200:
                    module.fail_json(
                        msg="Failed to create rule {0} in policy {1}. Error: {2}".format(
                            module.params["rule"], policy_name, get_error_message(res)
                        )
                    )
        else:
            old_policy_rule = list(current_policy_rule.items)[0]
            # Lists are compared order-insensitively (the array may return
            # them in any order) and fields the task did not set keep their
            # current value, including the rule effect.
            current_rule = {
                "actions": _sorted_or_none(old_policy_rule.actions),
                "resources": _sorted_or_none(old_policy_rule.resources),
                "ips": _sorted_or_none(
                    getattr(old_policy_rule.conditions, "source_ips", None)
                ),
                "prefixes": _sorted_or_none(
                    getattr(old_policy_rule.conditions, "s3_prefixes", None)
                ),
                "delimiters": _sorted_or_none(
                    getattr(old_policy_rule.conditions, "s3_delimiters", None)
                ),
                "effect": getattr(old_policy_rule, "effect", None),
            }
            new_rule = {
                "actions": _sorted_or_none(module.params["actions"])
                or current_rule["actions"],
                "resources": _sorted_or_none(module.params["object_resources"])
                or current_rule["resources"],
                "ips": _sorted_or_none(module.params["source_ips"])
                or current_rule["ips"],
                "prefixes": _sorted_or_none(module.params["s3_prefixes"])
                or current_rule["prefixes"],
                "delimiters": _sorted_or_none(module.params["s3_delimiters"])
                or current_rule["delimiters"],
                "effect": _default(module.params["effect"], current_rule["effect"]),
            }
            if current_rule != new_rule:
                changed = True
                if not module.check_mode:
                    conditions = PolicyRuleObjectAccessCondition(
                        source_ips=new_rule["ips"],
                        s3_prefixes=new_rule["prefixes"],
                        s3_delimiters=new_rule["delimiters"],
                    )
                    rule_kwargs = {
                        "actions": new_rule["actions"],
                        "resources": new_rule["resources"],
                        "conditions": conditions,
                    }
                    if new_rule["effect"] is not None:
                        rule_kwargs["effect"] = new_rule["effect"]
                    # PolicyRuleObjectAccess is the response model and drops
                    # `effect` from the request body; the PATCH body model
                    # (as the SDK itself types it) is PolicyRuleObjectAccessPost.
                    rule = PolicyRuleObjectAccessPost(**rule_kwargs)
                    if (
                        LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
                        and module.params["context"]
                    ):
                        res = blade.patch_object_store_access_policies_rules(
                            policy_names=[policy_name],
                            names=[module.params["rule"]],
                            rule=rule,
                            enforce_action_restrictions=module.params[
                                "ignore_enforcement"
                            ],
                            context_names=[module.params["context"]],
                        )
                    else:
                        res = blade.patch_object_store_access_policies_rules(
                            policy_names=[policy_name],
                            names=[module.params["rule"]],
                            rule=rule,
                            enforce_action_restrictions=module.params[
                                "ignore_enforcement"
                            ],
                        )
                    if res.status_code != 200:
                        module.fail_json(
                            msg="Failed to update rule {0} in policy {1}. Error: {2}".format(
                                module.params["rule"],
                                policy_name,
                                get_error_message(res),
                            )
                        )
    if module.params["user"]:
        member_name = module.params["account"] + "/" + module.params["user"]
        if (
            LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
            and module.params["context"]
        ):
            res = blade.get_object_store_access_policies_object_store_users(
                policy_names=[policy_name],
                member_names=[member_name],
                context_names=[module.params["context"]],
            )
        else:
            res = blade.get_object_store_access_policies_object_store_users(
                policy_names=[policy_name], member_names=[member_name]
            )
        if (
            not _answered(
                module,
                res,
                "user {0} of policy {1}".format(member_name, policy_name),
            )
            or res.total_item_count == 0
        ):
            changed = True
            if not module.check_mode:
                if (
                    LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
                    and module.params["context"]
                ):
                    res = blade.post_object_store_access_policies_object_store_users(
                        member_names=[member_name],
                        policy_names=[policy_name],
                        context_names=[module.params["context"]],
                    )
                else:
                    res = blade.post_object_store_access_policies_object_store_users(
                        member_names=[member_name], policy_names=[policy_name]
                    )
                if res.status_code != 200:
                    module.fail_json(
                        msg="Failed to add user {0} to policy {1}. Error: {2}".format(
                            member_name, policy_name, get_error_message(res)
                        )
                    )
    module.exit_json(changed=changed)


def copy_os_policy_rule(module, blade):
    """Copy an existing policy rule to a new policy"""
    changed = True
    versions = get_rest_api_version(blade)
    policy_name = module.params["account"] + "/" + module.params["name"]
    if not module.params["target_rule"]:
        module.params["target_rule"] = module.params["rule"]
    if (
        LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
        and module.params["context"]
    ):
        res = blade.get_object_store_access_policies_rules(
            policy_names=[module.params["target"]],
            names=[module.params["target_rule"]],
            context_names=[module.params["context"]],
        )
    else:
        res = blade.get_object_store_access_policies_rules(
            policy_names=[module.params["target"]], names=[module.params["target_rule"]]
        )
    if _answered(
        module,
        res,
        "rule {0} of policy {1}".format(
            module.params["target_rule"], module.params["target"]
        ),
    ):
        module.fail_json(
            msg="Target rule {0} already exists in policy {1}".format(
                module.params["target_rule"], module.params["target"]
            )
        )
    current_rule = _lookup(
        module,
        blade.get_object_store_access_policies_rules(
            policy_names=[policy_name],
            names=[module.params["rule"]],
            **_context_kwargs(module, versions),
        ),
        "rule {0} of policy".format(module.params["rule"]),
        policy_name,
    )
    if current_rule is None:
        module.fail_json(
            msg="Rule {0} does not exist in policy {1}".format(
                module.params["rule"], policy_name
            )
        )
    if not module.check_mode:
        conditions = PolicyRuleObjectAccessCondition(
            source_ips=current_rule.conditions.source_ips,
            s3_delimiters=current_rule.conditions.s3_delimiters,
            s3_prefixes=current_rule.conditions.s3_prefixes,
        )
        rule_kwargs = {
            "actions": current_rule.actions,
            "resources": current_rule.resources,
            "conditions": conditions,
        }
        if getattr(current_rule, "effect", None) is not None:
            # Keep a deny rule a deny rule when it is copied.
            rule_kwargs["effect"] = current_rule.effect
        rule = PolicyRuleObjectAccessPost(**rule_kwargs)
        if (
            LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
            and module.params["context"]
        ):
            res = blade.post_object_store_access_policies_rules(
                policy_names=module.params["target"],
                names=[module.params["target_rule"]],
                enforce_action_restrictions=module.params["ignore_enforcement"],
                rule=rule,
                context_names=[module.params["context"]],
            )
        else:
            res = blade.post_object_store_access_policies_rules(
                policy_names=module.params["target"],
                names=[module.params["target_rule"]],
                enforce_action_restrictions=module.params["ignore_enforcement"],
                rule=rule,
            )
        if res.status_code != 200:
            module.fail_json(
                msg="Failed to copy rule {0} from policy {1} to policy {2}. "
                "Error: {3}".format(
                    module.params["rule"],
                    policy_name,
                    module.params["target"],
                    get_error_message(res),
                )
            )
    module.exit_json(changed=changed)


def delete_snap_policy(module, blade, policy=None):
    """Delete snapshot policy

    If any rule parameters are provided then delete any rules that match
    all of the parameters provided.
    If no rule parameters are provided delete the entire policy, under the
    name the array stores it by: the name of I(policy), the policy main()
    found.
    """

    changed = False
    versions = get_rest_api_version(blade)
    rule_delete = False
    if (
        module.params["at"]
        or module.params["every"]
        or module.params["timezone"]
        or module.params["keep_for"]
    ):
        rule_delete = True
    if rule_delete:
        wanted_at = None
        if module.params["at"]:
            try:
                wanted_at = time_to_milliseconds(module.params["at"])
            except TimeConversionError:
                # no rule has a time that cannot be read: nothing to remove
                module.exit_json(changed=False)
        current_policy = _current_policy(
            module,
            blade.get_policies(
                names=[module.params["name"]], **_context_kwargs(module, versions)
            ),
            "snapshot policy",
        )
        stored = _stored_name(current_policy, module.params["name"])
        for rule in current_policy.rules or []:
            current_rule = {
                "at": rule.at,
                "every": rule.every,
                "keep_for": rule.keep_for,
                "time_zone": rule.time_zone,
            }
            if not module.params["at"]:
                delete_at = rule.at
            else:
                delete_at = wanted_at
            if module.params["keep_for"]:
                delete_keep_for = module.params["keep_for"]
            else:
                delete_keep_for = int(rule.keep_for / 1000)
            if module.params["every"]:
                delete_every = module.params["every"]
            else:
                delete_every = int(rule.every / 1000)
            if not module.params["timezone"]:
                delete_tz = rule.time_zone
            else:
                delete_tz = module.params["timezone"]
            delete_rule = {
                "at": delete_at,
                "every": delete_every * 1000,
                "keep_for": delete_keep_for * 1000,
                "time_zone": delete_tz,
            }
            if current_rule == delete_rule:
                changed = True
                attr = SnapshotPolicyPatch(remove_rules=[delete_rule])
                if not module.check_mode:
                    if (
                        LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
                        and module.params["context"]
                    ):
                        res = blade.patch_policies(
                            destroy_snapshots=module.params["destroy_snapshots"],
                            names=[stored],
                            policy=attr,
                            context_names=[module.params["context"]],
                        )
                    else:
                        res = blade.patch_policies(
                            destroy_snapshots=module.params["destroy_snapshots"],
                            names=[stored],
                            policy=attr,
                        )
                    if res.status_code != 200:
                        module.fail_json(
                            msg="Failed to delete policy rule {0}. Error: {1}".format(
                                module.params["name"], get_error_message(res)
                            )
                        )
    else:
        changed = True
        if not module.check_mode:
            stored = _stored_name(policy, module.params["name"])
            if (
                LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
                and module.params["context"]
            ):
                res = blade.delete_policies(
                    names=[stored],
                    context_names=[module.params["context"]],
                )
            else:
                res = blade.delete_policies(names=[stored])
            if res.status_code != 200:
                module.fail_json(
                    msg="Failed to delete policy {0}. Error: {1}".format(
                        module.params["name"], get_error_message(res)
                    )
                )
    module.exit_json(changed=changed)


def create_snap_policy(module, blade):
    """Create snapshot policy"""
    changed = True
    versions = get_rest_api_version(blade)
    if (
        module.params["keep_for"]
        and not module.params["every"]
        or module.params["every"]
        and not module.params["keep_for"]
    ):
        module.fail_json(msg="`keep_for` and `every` are required.")
    if module.params["timezone"] and not module.params["at"]:
        module.fail_json(msg="`timezone` requires `at` to be provided.")
    if module.params["at"] and not module.params["every"]:
        module.fail_json(msg="`at` requires `every` to be provided.")

    # Members are looked up before the policy is created, and in check mode:
    # a member the array cannot attach must not leave an empty policy behind.
    ctx = _context_kwargs(module, versions)
    for filesystem in module.params["filesystem"] or []:
        _require_file_system(module, blade, filesystem, ctx)
    remotes = {}
    for link in module.params["replica_link"] or []:
        remotes[link] = _replica_link(module, blade, link, ctx).remote.name

    # The rule is checked before the check-mode branch, so check mode fails
    # for a rule a real run refuses.
    if module.params["at"] and module.params["every"]:
        if not module.params["every"] % 86400 == 0:
            module.fail_json(
                msg="At time can only be set if every value is a multiple of 86400"
            )
        if not module.params["timezone"]:
            module.params["timezone"] = _get_local_tz(module)
            if module.params["timezone"] not in pytz.all_timezones_set:
                module.fail_json(
                    msg="Timezone {0} is not valid".format(module.params["timezone"])
                )
    if not module.params["keep_for"]:
        module.params["keep_for"] = 0
    if not module.params["every"]:
        module.params["every"] = 0
    if module.params["keep_for"] < module.params["every"]:
        module.fail_json(msg="Retention period cannot be less than snapshot interval.")
    if module.params["at"] and not module.params["timezone"]:
        module.params["timezone"] = _get_local_tz(module)
        if module.params["timezone"] not in set(pytz.all_timezones_set):
            module.fail_json(
                msg="Timezone {0} is not valid".format(module.params["timezone"])
            )
    if module.params["keep_for"]:
        if not 300 <= module.params["keep_for"] <= 34560000:
            module.fail_json(msg="keep_for parameter is out of range (300 to 34560000)")
        if not 300 <= module.params["every"] <= 34560000:
            module.fail_json(msg="every parameter is out of range (300 to 34560000)")

    if not module.check_mode:
        if module.params["keep_for"]:
            if module.params["at"]:
                attr = Policy(
                    enabled=module.params["enabled"],
                    rules=[
                        PolicyRule(
                            keep_for=module.params["keep_for"] * 1000,
                            every=module.params["every"] * 1000,
                            at=time_to_milliseconds(module.params["at"]),
                            time_zone=module.params["timezone"],
                        )
                    ],
                )
            else:
                attr = Policy(
                    enabled=module.params["enabled"],
                    rules=[
                        PolicyRule(
                            keep_for=module.params["keep_for"] * 1000,
                            every=module.params["every"] * 1000,
                        )
                    ],
                )
        else:
            attr = Policy(enabled=module.params["enabled"])
        if (
            LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
            and module.params["context"]
        ):
            res = blade.post_policies(
                names=[module.params["name"]],
                policy=attr,
                context_names=[module.params["context"]],
            )
        else:
            res = blade.post_policies(names=[module.params["name"]], policy=attr)
        if res.status_code != 200:
            module.fail_json(
                msg="Failed to create snapshot policy {0}. Error: {1}".format(
                    module.params["name"], get_error_message(res)
                )
            )
        for filesystem in module.params["filesystem"] or []:
            res = blade.post_policies_file_systems(
                policy_names=[module.params["name"]],
                member_names=[filesystem],
                **ctx,
            )
            if res.status_code != 200:
                module.fail_json(
                    msg="Failed to add filesystem {0} to "
                    "policy {1}. Error: {2}".format(
                        filesystem, module.params["name"], get_error_message(res)
                    )
                )
        for link in module.params["replica_link"] or []:
            res = blade.post_policies_file_system_replica_links(
                policy_names=[module.params["name"]],
                local_file_system_names=[link],
                remote_names=[remotes[link]],
                **ctx,
            )
            if res.status_code != 200:
                module.fail_json(
                    msg="Failed to connect filesystem replica link {0} to policy {1}. "
                    "Error: {2}".format(
                        link, module.params["name"], get_error_message(res)
                    )
                )
    module.exit_json(changed=changed)


def update_snap_policy(module, blade):
    """Update snapshot policy

    Add new rules to the policy using this function.
    Should it be necessary to modify an existing rule these are the rules:

    Due to the 'best fit' nature of Purity we only add new rulkes in this function.
    If you trying to update an existing rule, then this should be done by deleting
    the current rule and then adding the new rule.

    Purity may recover some snapshots as long as the add happens before the eradication delay
    (typically 24h) causes the snapshots to be eradicated.
    """

    changed = False
    versions = get_rest_api_version(blade)
    if module.params["state"] == "present":
        # What a rule needs decides nothing for a state=absent call, which
        # reaches here to detach members.
        if (
            module.params["keep_for"]
            and not module.params["every"]
            or module.params["every"]
            and not module.params["keep_for"]
        ):
            module.fail_json(msg="`keep_for` and `every` are required.")
        if module.params["timezone"] and not module.params["at"]:
            module.fail_json(msg="`timezone` requires `at` to be provided.")
        if module.params["at"] and not module.params["every"]:
            module.fail_json(msg="`at` requires `every` to be provided.")
    ctx = _context_kwargs(module, versions)
    current_policy = _current_policy(
        module,
        blade.get_policies(names=[module.params["name"]], **ctx),
        "snapshot policy",
    )
    # members are detached under the name the array stores the policy by
    stored = _stored_name(current_policy, module.params["name"])
    current_rules = current_policy.rules or []
    # Rules and the enabled state are only reconciled for state=present; a
    # state=absent call reaches here to detach members and must not re-enable
    # the policy through the default of `enabled`.
    if module.params["state"] == "present":
        # Snapshot policies carry a single schedule rule. Fall back to the
        # existing rule's value for any field the task did not specify, so a
        # partial update (e.g. changing only keep_for) does not reset the
        # other fields to zero.
        existing_rule = current_rules[0] if current_rules else None
        if module.params["at"]:
            new_at = time_to_milliseconds(module.params["at"])
        elif existing_rule is not None:
            new_at = existing_rule.at
        else:
            new_at = None
        if module.params["keep_for"]:
            new_keep_for = module.params["keep_for"]
        elif existing_rule is not None:
            new_keep_for = int(existing_rule.keep_for / 1000)
        else:
            new_keep_for = 0
        if module.params["every"]:
            new_every = module.params["every"]
        elif existing_rule is not None:
            new_every = int(existing_rule.every / 1000)
        else:
            new_every = 0
        if module.params["timezone"]:
            new_tz = module.params["timezone"]
        elif existing_rule is not None:
            new_tz = existing_rule.time_zone
        else:
            new_tz = None
        new_rule = {
            "at": new_at,
            "every": new_every * 1000,
            "keep_for": new_keep_for * 1000,
            "time_zone": new_tz,
        }
        # Only add the rule when no existing rule already matches it, so a
        # second rule is not re-added on every run.
        rule_exists = any(
            {
                "at": rule.at,
                "every": rule.every,
                "keep_for": rule.keep_for,
                "time_zone": rule.time_zone,
            }
            == new_rule
            for rule in current_rules
        )
        add_rule = bool(new_every or new_keep_for) and not rule_exists
        # The enabled state is reconciled on its own, not only when a rule is
        # added.
        enable_change = current_policy.enabled != module.params["enabled"]
        if add_rule:
            # Checked before the check-mode branch, so check mode fails for
            # a rule a real run refuses.
            if new_at is not None and new_every % 86400 != 0:
                module.fail_json(
                    msg="At time can only be set if every value is a "
                    "multiple of 86400"
                )
            if new_at is not None and not new_tz:
                new_tz = _get_local_tz(module)
                if new_tz not in pytz.all_timezones_set:
                    module.fail_json(msg="Timezone {0} is not valid".format(new_tz))
            if new_keep_for < new_every:
                module.fail_json(
                    msg="Retention period cannot be less than snapshot interval."
                )
            if not 300 <= new_keep_for <= 34560000:
                module.fail_json(
                    msg="keep_for parameter is out of range (300 to 34560000)"
                )
            if not 300 <= new_every <= 34560000:
                module.fail_json(
                    msg="every parameter is out of range (300 to 34560000)"
                )
        if add_rule or enable_change:
            changed = True
            if not module.check_mode:
                if add_rule:
                    rule_kwargs = {
                        "keep_for": new_keep_for * 1000,
                        "every": new_every * 1000,
                    }
                    if new_at is not None:
                        rule_kwargs["at"] = new_at
                        rule_kwargs["time_zone"] = new_tz
                    attr = SnapshotPolicyPatch(
                        enabled=module.params["enabled"],
                        add_rules=[PolicyRule(**rule_kwargs)],
                    )
                else:
                    attr = SnapshotPolicyPatch(enabled=module.params["enabled"])
                res = blade.patch_policies(
                    names=[module.params["name"]], policy=attr, **ctx
                )
                if res.status_code != 200:
                    module.fail_json(
                        msg="Failed to update snapshot policy {0}. Error: {1}".format(
                            module.params["name"], get_error_message(res)
                        )
                    )

    if module.params["filesystem"]:
        # The array matches names without regard to case and returns the
        # stored spelling, so members are compared lower-cased.
        member_filesystems = [
            member.member.name
            for member in _policy_members(
                module,
                blade.get_policies_file_systems(
                    policy_names=[module.params["name"]], **ctx
                ),
                "file systems",
            )
        ]
        current_filesystems = [str(member).lower() for member in member_filesystems]
        if module.params["state"] == "present":
            for new_fs in module.params["filesystem"]:
                if new_fs.lower() in current_filesystems:
                    continue
                current_filesystems.append(new_fs.lower())
                changed = True
                _require_file_system(module, blade, new_fs, ctx)
                if not module.check_mode:
                    res = blade.post_policies_file_systems(
                        policy_names=[module.params["name"]],
                        member_names=[new_fs],
                        **ctx,
                    )
                    if res.status_code != 200:
                        module.fail_json(
                            msg="Failed to add filesystem {0} to "
                            "policy {1}. Error: {2}".format(
                                new_fs, module.params["name"], get_error_message(res)
                            )
                        )
        else:
            # A member is detached under the name the array stores it by,
            # which the read returned; the array ignores blanks around a name.
            stored_filesystems = dict(
                (str(member).lower(), member) for member in member_filesystems
            )
            for old_fs in module.params["filesystem"]:
                key = old_fs.strip().lower()
                if key not in current_filesystems:
                    continue
                current_filesystems.remove(key)
                changed = True
                if not module.check_mode:
                    res = blade.delete_policies_file_systems(
                        policy_names=[stored],
                        member_names=[stored_filesystems[key]],
                        **ctx,
                    )
                    if res.status_code != 200:
                        module.fail_json(
                            msg="Failed to remove filesystem {0} from "
                            "policy {1}. Error: {2}".format(
                                old_fs, module.params["name"], get_error_message(res)
                            )
                        )
    if module.params["replica_link"]:
        # A replica link is named after its local file system and is
        # addressed by that name and its remote. Keep the remote of every
        # link the policy is attached to, keyed by the lower-cased name.
        current_links = {}
        # the name the array stores each local file system by, to detach under
        stored_links = {}
        for member in _policy_members(
            module,
            blade.get_policies_file_system_replica_links(
                policy_names=[module.params["name"]], **ctx
            ),
            "replica links",
        ):
            local, remote = _member_link(member)
            current_links[str(local).lower()] = remote
            stored_links[str(local).lower()] = local
        if module.params["state"] == "present":
            for new_rl in module.params["replica_link"]:
                if new_rl.lower() in current_links:
                    continue
                changed = True
                remote = _replica_link(module, blade, new_rl, ctx).remote.name
                current_links[new_rl.lower()] = remote
                if not module.check_mode:
                    res = blade.post_policies_file_system_replica_links(
                        policy_names=[module.params["name"]],
                        local_file_system_names=[new_rl],
                        remote_names=[remote],
                        **ctx,
                    )
                    if res.status_code != 200:
                        module.fail_json(
                            msg="Failed to add replica link {0} to "
                            "policy {1}. Error: {2}".format(
                                new_rl, module.params["name"], get_error_message(res)
                            )
                        )
        else:
            for old_rl in module.params["replica_link"]:
                key = old_rl.strip().lower()
                if key not in current_links:
                    continue
                changed = True
                remote = current_links.pop(key)
                if not remote:
                    remote = _replica_link(module, blade, old_rl, ctx).remote.name
                if not module.check_mode:
                    res = blade.delete_policies_file_system_replica_links(
                        policy_names=[stored],
                        local_file_system_names=[stored_links[key] or old_rl],
                        remote_names=[remote],
                        **ctx,
                    )
                    if res.status_code != 200:
                        module.fail_json(
                            msg="Failed to remove replica link {0} from "
                            "policy {1}. Error: {2}".format(
                                old_rl, module.params["name"], get_error_message(res)
                            )
                        )

    module.exit_json(changed=changed)


def rename_snap_policy(module, blade):
    """Rename snapshot policy"""

    changed = True
    versions = get_rest_api_version(blade)
    if module.check_mode:
        # No Purity//FB release renames a snapshot policy (see below), so
        # check mode must not predict a change the real run cannot make.
        module.fail_json(
            msg="Failed to rename snapshot policy {0} to {1}: Purity//FB does "
            "not support renaming snapshot policies (REST {2}).".format(
                module.params["name"], module.params["rename"], versions
            )
        )
    if not module.check_mode:
        # Policy keeps `name` in the request body (SnapshotPolicyPatch strips
        # it as read-only), so this is the only way to ask for a rename.
        res = blade.patch_policies(
            names=[module.params["name"]],
            policy=Policy(name=module.params["rename"]),
            **_context_kwargs(module, versions),
        )
        if res.status_code != 200:
            # Purity//FB 4.8.8 (REST 2.30) rejects the request outright
            # ("Missing or invalid parameter"); older releases accept it and
            # keep the old name (handled below). Either way the array has no
            # rename for snapshot policies, so say so rather than echo the raw
            # error.
            module.fail_json(
                msg="Failed to rename snapshot policy {0} to {1}: Purity//FB does "
                "not support renaming snapshot policies (REST {2}; the array "
                "answered: {3}).".format(
                    module.params["name"],
                    module.params["rename"],
                    versions,
                    get_error_message(res),
                )
            )
        # Purity//FB 4.6.4 (REST 2.21) answers 200 to a body of {"name": ...}
        # on PATCH /policies but silently keeps the old name, whether
        # addressed by names or ids. Check the result rather than report a
        # rename that never happened.
        res = blade.get_policies(
            names=[module.params["rename"]], **_context_kwargs(module, versions)
        )
        if res.status_code != 200:
            module.fail_json(
                msg="Failed to rename snapshot policy {0} to {1}: the array "
                "accepted the request but kept the old name. Purity//FB does "
                "not support renaming snapshot policies (REST {2}).".format(
                    module.params["name"], module.params["rename"], versions
                )
            )
    module.exit_json(changed=changed)


def _source_rules(module, blade, source, ctx):
    """Return the rules of the NFS or SMB policy I(source), to copy them.

    A refused read fails the task with the array's message. It is made
    before the target is created and in check mode too: a source whose
    rules cannot be read is never copied as a policy without rules.
    """
    policy_type = module.params["policy_type"]
    if policy_type == "nfs":
        rule_getter = blade.get_nfs_export_policies_rules
    elif policy_type == "smb_client":
        rule_getter = blade.get_smb_client_policies_rules
    else:
        rule_getter = blade.get_smb_share_policies_rules
    res = rule_getter(policy_names=[source.name], **ctx)
    if res.status_code != 200:
        _read_refused(
            module,
            res,
            "the rules of policy {0}".format(module.params["name"]),
            get_error_message(res),
        )
    return list(res.items)


def _copy_rule_policy(module, blade, source, versions, ctx, rules):
    """Create the target of a copy for NFS and SMB policies.

    The target is created empty, disabled if the source is disabled, and then
    every rule of I(rules), the rules of the source, is re-created on it in
    evaluation order. Returns the last SDK response so the caller can report
    a failure.
    """
    policy_type = module.params["policy_type"]
    target = module.params["target"]
    if policy_type == "nfs":
        poster = blade.post_nfs_export_policies
        patcher = blade.patch_nfs_export_policies
        rule_poster = blade.post_nfs_export_policies_rules
        policy_model = NfsExportPolicy
    elif policy_type == "smb_client":
        poster = blade.post_smb_client_policies
        patcher = blade.patch_smb_client_policies
        rule_poster = blade.post_smb_client_policies_rules
        policy_model = SmbClientPolicy
    else:
        poster = blade.post_smb_share_policies
        patcher = blade.patch_smb_share_policies
        rule_poster = blade.post_smb_share_policies_rules
        policy_model = SmbSharePolicy
    res = poster(names=[target], **ctx)
    if res.status_code != 200:
        return res
    if not source.enabled:
        res = patcher(names=[target], policy=policy_model(enabled=False), **ctx)
        if res.status_code != 200:
            return res
    rules = list(rules)
    if policy_type != "smb_share":
        # Client rules are evaluated in index order; share rules have no index.
        rules.sort(key=lambda rule: rule.index)
    for rule in rules:
        if policy_type == "nfs":
            new_rule = _nfs_rule(
                versions,
                client=rule.client,
                permission=rule.permission,
                access=getattr(rule, "access", None),
                anonuid=_anon_id(getattr(rule, "anonuid", None)),
                anongid=_anon_id(getattr(rule, "anongid", None)),
                fileid_32bit=rule.fileid_32bit,
                atime=rule.atime,
                secure=rule.secure,
                security=rule.security,
            )
        elif policy_type == "smb_client":
            if LooseVersion(SMB_ENCRYPT_API_VERSION) <= LooseVersion(versions):
                new_rule = SmbClientPolicyRule(
                    client=rule.client,
                    permission=rule.permission,
                    encryption=rule.encryption,
                )
            else:
                new_rule = SmbClientPolicyRule(
                    client=rule.client, permission=rule.permission
                )
        else:
            new_rule = SmbSharePolicyRule(
                principal=rule.principal,
                read=rule.read,
                change=rule.change,
                full_control=rule.full_control,
            )
        res = rule_poster(policy_names=[target], rule=new_rule, **ctx)
        if res.status_code != 200:
            return res
    return res


def copy_policy(module, blade, source):
    """Copy a snapshot, NFS, SMB or WORM policy to a new policy I(target).

    The REST API has no copy operation for these policy types, so the target
    is created with the source settings and the source rules are re-created
    on it. Network access policies cannot be created, so they cannot be
    copied either.
    """
    changed = True
    versions = get_rest_api_version(blade)
    ctx = _context_kwargs(module, versions)
    policy_type = module.params["policy_type"]
    target = module.params["target"]
    if not target:
        module.fail_json(msg="`target` is required when state is copy")
    if not source:
        module.fail_json(msg="Policy {0} does not exist".format(module.params["name"]))
    getters = {
        "snapshot": blade.get_policies,
        "nfs": blade.get_nfs_export_policies,
        "smb_client": blade.get_smb_client_policies,
        "smb_share": blade.get_smb_share_policies,
        "worm": blade.get_worm_data_policies,
    }
    if policy_type not in getters:
        module.fail_json(
            msg="Copy is not supported for {0} policies".format(policy_type)
        )
    if getters[policy_type](names=[target], **ctx).status_code == 200:
        module.fail_json(msg="Target policy {0} already exists".format(target))
    source_rules = []
    if policy_type in ("nfs", "smb_client", "smb_share"):
        source_rules = _source_rules(module, blade, source, ctx)
    if not module.check_mode:
        if policy_type == "snapshot":
            policy_kwargs = {"enabled": source.enabled}
            rules = []
            for rule in source.rules or []:
                rule_kwargs = {"every": rule.every, "keep_for": rule.keep_for}
                if rule.at is not None:
                    rule_kwargs["at"] = rule.at
                    rule_kwargs["time_zone"] = rule.time_zone
                rules.append(PolicyRule(**rule_kwargs))
            if rules:
                policy_kwargs["rules"] = rules
            res = blade.post_policies(
                names=[target], policy=Policy(**policy_kwargs), **ctx
            )
        elif policy_type == "worm":
            policy_kwargs = {
                "enabled": source.enabled,
                "mode": source.mode,
                "min_retention": source.min_retention,
                "max_retention": source.max_retention,
                "default_retention": source.default_retention,
                "retention_lock": source.retention_lock,
            }
            # commit_mode and the autocommit configuration exist from REST 2.29
            commit_mode = getattr(source, "commit_mode", None)
            if commit_mode is not None:
                policy_kwargs["commit_mode"] = commit_mode
            # The array reports an autocommit configuration for every policy
            # but accepts one only for a policy that commits automatically.
            if commit_mode in ("autocommit", "hybrid"):
                source_autocommit = getattr(source, "autocommit_config", None)
                autocommit_config = _worm_autocommit_config(
                    getattr(source_autocommit, "delay_on", None),
                    getattr(source_autocommit, "delay_period", None),
                )
                if autocommit_config is not None:
                    policy_kwargs["autocommit_config"] = autocommit_config
            res = blade.post_worm_data_policies(
                names=[target], policy=WormDataPolicy(**policy_kwargs), **ctx
            )
        else:
            res = _copy_rule_policy(module, blade, source, versions, ctx, source_rules)
        if res.status_code != 200:
            module.fail_json(
                msg="Failed to copy policy {0} to {1}. Error: {2}".format(
                    module.params["name"], target, get_error_message(res)
                )
            )
    module.exit_json(changed=changed)


def main():
    argument_spec = purefb_argument_spec()
    argument_spec.update(
        dict(
            state=dict(
                type="str", default="present", choices=["absent", "present", "copy"]
            ),
            policy_type=dict(
                type="str",
                default="snapshot",
                choices=[
                    "snapshot",
                    "access",
                    "nfs",
                    "smb_share",
                    "smb_client",
                    "network",
                    "worm",
                ],
            ),
            enabled=dict(type="bool", default=True),
            timezone=dict(type="str"),
            name=dict(type="str"),
            at=dict(type="str"),
            every=dict(type="int"),
            keep_for=dict(type="int"),
            filesystem=dict(type="list", elements="str"),
            replica_link=dict(type="list", elements="str"),
            account=dict(type="str"),
            target=dict(type="str"),
            target_rule=dict(type="str"),
            rename=dict(type="str"),
            rule=dict(type="str"),
            user=dict(type="str"),
            effect=dict(type="str", choices=["allow", "deny"]),
            actions=dict(type="list", elements="str"),
            object_resources=dict(type="list", elements="str"),
            source_ips=dict(type="list", elements="str"),
            s3_prefixes=dict(type="list", elements="str"),
            s3_delimiters=dict(type="list", elements="str"),
            ignore_enforcement=dict(type="bool", default=True),
            force_delete=dict(type="bool", default=False),
            # Rule fields carry no argspec default so that an update only
            # touches what the task set; the defaults are applied on create.
            access=dict(
                type="str",
                choices=["root-squash", "all-squash", "no-squash"],
            ),
            anonuid=dict(type="int"),
            anongid=dict(type="int"),
            atime=dict(type="bool"),
            client=dict(type="str"),
            fileid_32bit=dict(type="bool"),
            permission=dict(type="str", choices=["rw", "ro"]),
            secure=dict(type="bool"),
            destroy_snapshots=dict(type="bool", default=False),
            security=dict(
                type="list",
                elements="str",
                choices=["sys", "krb5", "krb5i", "krb5p"],
            ),
            before_rule=dict(type="int"),
            principal=dict(type="str"),
            change=dict(type="str", choices=["deny", "allow", ""]),
            read=dict(type="str", choices=["deny", "allow", ""]),
            full_control=dict(type="str", choices=["deny", "allow", ""]),
            smb_encryption=dict(
                type="str",
                choices=["disabled", "optional", "required"],
            ),
            desc=dict(type="str", default=""),
            interfaces=dict(
                type="list",
                elements="str",
                choices=[
                    "management-ssh",
                    "management-rest-api",
                    "management-web-ui",
                    "snmp",
                    "local-network-superuser-password-access",
                ],
            ),
            default_retention=dict(type="str"),
            min_retention=dict(type="str"),
            max_retention=dict(type="str"),
            retention_lock=dict(type="str", choices=["locked", "unlocked"]),
            commit_mode=dict(type="str", choices=["manual", "autocommit", "hybrid"]),
            autocommit_delay_on=dict(
                type="str", choices=["creation", "last_modification"]
            ),
            autocommit_delay_period=dict(type="str"),
            context=dict(type="str", default=""),
        )
    )

    required_if = [
        ["policy_type", "access", ["account", "name"]],
        ["policy_type", "nfs", ["name"]],
        ["policy_type", "smb_client", ["name"]],
        ["policy_type", "smb_share", ["name"]],
    ]

    module = AnsibleModule(
        argument_spec,
        required_if=required_if,
        supports_check_mode=True,
    )

    state = module.params["state"]
    if state != "absent":
        # What a rule needs to be created or changed decides nothing for a
        # removal, which matches on the options the task gives.
        if (module.params["keep_for"] is None) != (module.params["every"] is None):
            module.fail_json(msg="parameters are required together: keep_for, every")
        if (
            module.params["policy_type"] == "network"
            and module.params["interfaces"] is None
        ):
            module.fail_json(
                msg="policy_type is network but all of the following are "
                "missing: interfaces"
            )
    if module.params["name"] is None:
        # Every task is about one policy. Without a name the requests would
        # carry None, which the array takes for a policy called None: such
        # a policy would be read, created, changed, copied or removed.
        module.fail_json(
            msg="policy_type is {0} but all of the following are missing: "
            "name".format(module.params["policy_type"])
        )

    if not HAS_PYTZ:
        module.fail_json(msg="pytz is required for this module")

    if state == "absent":
        _settle_removal(module)
    else:
        _refuse_name_pattern(module)
        _refuse_principal_pattern(module)
    blade = get_system(module)
    versions = get_rest_api_version(blade)
    # the context the task names, before a default is put in its place
    task_context = module.params["context"]
    if (
        LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
        and not module.params["context"]
    ):
        # Only default the context to the local array name when this array is a
        # member of a fleet. A standalone array is "not in a fleet" and rejects
        # fleet context, so leave context unset - no context_names is then sent.
        fleet_res = blade.get_fleets()
        if fleet_res.status_code == 200 and list(fleet_res.items):
            module.params["context"] = _local_array_name(module, blade)
    ctx = _context_kwargs(module, versions)
    name = module.params["name"]
    # A new name is only acted on with state=present.
    renaming = state == "present" and bool(module.params["rename"])
    if module.params["policy_type"] == "access":
        if not HAS_PYPURECLIENT:
            module.fail_json(msg="py-pure-client sdk is required for this module")
        if "::" in name and state != "absent":
            # An access policy is in the realm of its account and never
            # carries a realm of its own; the array refuses such a name
            # without a reason, so say what to write instead. A removing
            # task goes on: the array has no policy of that name.
            module.fail_json(
                msg="Access policy name {0} cannot carry a realm. An access "
                "policy is in the realm of its account: for a policy in a "
                "realm put the realm on account (realm::account) and give "
                "name without it.".format(name)
            )
        policy_name = module.params["account"] + "/" + name
        policy = _lookup(
            module,
            blade.get_object_store_access_policies(names=[policy_name], **ctx),
            "access policy",
            policy_name,
        )
        user_exists = True
        # A removing task without the policy has nothing to detach a user from.
        if module.params["user"] and (policy or state != "absent"):
            member_name = module.params["account"] + "/" + module.params["user"]
            if (
                LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
                and module.params["context"]
            ):
                res = blade.get_object_store_users(
                    names=[member_name], context_names=[module.params["context"]]
                )
            else:
                res = blade.get_object_store_users(names=[member_name])
            if state == "absent":
                # A user that does not exist is not attached to the policy:
                # nothing to detach. Any other refusal of the read fails.
                user_exists = _answered(
                    module, res, "object store user {0}".format(member_name)
                )
            elif res.status_code != 200:
                module.fail_json(
                    msg="User {0} does not exist in account {1}. Error: {2}".format(
                        module.params["user"],
                        module.params["account"],
                        get_error_message(res),
                    )
                )
        if state == "present":
            _check_os_actions(module, blade, versions)
        if policy and state == "present":
            update_os_policy(module, blade)
        elif state == "present" and not policy:
            create_os_policy(module, blade)
        elif state == "absent" and policy:
            delete_os_policy(module, blade, policy, user_exists)
        elif state == "copy":
            if not module.params["target"] or not module.params["rule"]:
                module.fail_json(
                    msg="`target` and `rule` are required to copy an access policy rule"
                )
            if not policy:
                module.fail_json(
                    msg="Policy {0}/{1} does not exist".format(
                        module.params["account"], module.params["name"]
                    )
                )
            if "/" not in module.params["target"]:
                module.fail_json(
                    msg='Incorrect format for target policy. Must be "<account>/<name>"'
                )
            if (
                LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
                and module.params["context"]
            ):
                res = blade.get_object_store_access_policies(
                    names=[module.params["target"]],
                    context_names=[module.params["context"]],
                )
            else:
                res = blade.get_object_store_access_policies(
                    names=[module.params["target"]]
                )
            if res.status_code != 200:
                module.fail_json(
                    msg="Target policy {0} does not exist".format(
                        module.params["target"]
                    )
                )
            copy_os_policy_rule(module, blade)
    elif module.params["policy_type"] == "nfs":
        if LooseVersion(NFS_POLICY_API_VERSION) > LooseVersion(versions):
            module.fail_json(
                msg=(
                    "Minimum FlashBlade REST version required: {0}".format(
                        NFS_POLICY_API_VERSION
                    )
                )
            )
        if not HAS_PYPURECLIENT:
            module.fail_json(msg="py-pure-client sdk is required for this module")
        policy, new_policy = _find_policies(
            module, blade.get_nfs_export_policies, "NFS export policy", ctx, renaming
        )
        if renaming:
            if _rename_needed(module, "NFS export policy", policy, new_policy):
                rename_nfs_policy(module, blade)
        elif policy and state == "present":
            if module.params["before_rule"]:
                if (
                    LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
                    and module.params["context"]
                ):
                    res = blade.get_nfs_export_policies_rules(
                        policy_names=[module.params["name"]],
                        names=[
                            module.params["name"]
                            + "."
                            + str(module.params["before_rule"])
                        ],
                        context_names=[module.params["context"]],
                    )
                else:
                    res = blade.get_nfs_export_policies_rules(
                        policy_names=[module.params["name"]],
                        names=[
                            module.params["name"]
                            + "."
                            + str(module.params["before_rule"])
                        ],
                    )
                if res.status_code != 200:
                    if not _nothing_to_be_before(
                        module, res, blade.get_nfs_export_policies_rules, ctx
                    ):
                        module.fail_json(
                            msg="Rule index {0} does not exist.".format(
                                module.params["before_rule"]
                            )
                        )
                    # there is no other rule to place the rule before
                    module.params["before_rule"] = None
            update_nfs_policy(module, blade)
        elif state == "present":
            create_nfs_policy(module, blade)
        elif state == "absent" and policy:
            delete_nfs_policy(module, blade, policy)
        elif state == "copy":
            copy_policy(module, blade, policy)
    elif module.params["policy_type"] == "smb_client":
        if LooseVersion(SMB_POLICY_API_VERSION) > LooseVersion(versions):
            module.fail_json(
                msg=(
                    "Minimum FlashBlade REST version required: {0}".format(
                        SMB_POLICY_API_VERSION
                    )
                )
            )
        if not HAS_PYPURECLIENT:
            module.fail_json(msg="py-pure-client sdk is required for this module")
        policy, new_policy = _find_policies(
            module, blade.get_smb_client_policies, "SMB client policy", ctx, renaming
        )
        if renaming:
            if _rename_needed(module, "SMB client policy", policy, new_policy):
                rename_smb_client_policy(module, blade)
        elif policy and state == "present":
            if module.params["before_rule"]:
                if (
                    LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions)
                    and module.params["context"]
                ):
                    res = blade.get_smb_client_policies_rules(
                        policy_names=[module.params["name"]],
                        names=[
                            module.params["name"]
                            + "."
                            + str(module.params["before_rule"])
                        ],
                        context_names=[module.params["context"]],
                    )
                else:
                    res = blade.get_smb_client_policies_rules(
                        policy_names=[module.params["name"]],
                        names=[
                            module.params["name"]
                            + "."
                            + str(module.params["before_rule"])
                        ],
                    )
                if res.status_code != 200:
                    if not _nothing_to_be_before(
                        module, res, blade.get_smb_client_policies_rules, ctx
                    ):
                        module.fail_json(
                            msg="Rule index {0} does not exist.".format(
                                module.params["before_rule"]
                            )
                        )
                    # there is no other rule to place the rule before
                    module.params["before_rule"] = None
            update_smb_client_policy(module, blade)
        elif state == "present":
            create_smb_client_policy(module, blade)
        elif state == "absent" and policy:
            delete_smb_client_policy(module, blade, policy)
        elif state == "copy":
            copy_policy(module, blade, policy)
    elif module.params["policy_type"] == "smb_share":
        if LooseVersion(SMB_POLICY_API_VERSION) > LooseVersion(versions):
            module.fail_json(
                msg=(
                    "Minimum FlashBlade REST version required: {0}".format(
                        SMB_POLICY_API_VERSION
                    )
                )
            )
        if not HAS_PYPURECLIENT:
            module.fail_json(msg="py-pure-client sdk is required for this module")
        policy, new_policy = _find_policies(
            module, blade.get_smb_share_policies, "SMB share policy", ctx, renaming
        )
        if renaming:
            if _rename_needed(module, "SMB share policy", policy, new_policy):
                rename_smb_share_policy(module, blade)
        elif policy and state == "present":
            if module.params["before_rule"]:
                # Share rules are keyed by principal and have no index or
                # evaluation order, so there is nothing to move them before.
                module.fail_json(
                    msg="`before_rule` is not supported for SMB share policies"
                )
            update_smb_share_policy(module, blade)
        elif state == "present":
            create_smb_share_policy(module, blade)
        elif state == "absent" and policy:
            delete_smb_share_policy(module, blade, policy)
        elif state == "copy":
            copy_policy(module, blade, policy)
    elif module.params["policy_type"] == "network":
        if LooseVersion(NET_POLICY_API_VERSION) > LooseVersion(versions):
            module.fail_json(
                msg=(
                    "Minimum FlashBlade REST version required: {0}".format(
                        NET_POLICY_API_VERSION
                    )
                )
            )
        if not HAS_PYPURECLIENT:
            module.fail_json(msg="py-pure-client sdk is required for this module")
        # The network-access-policies endpoints take no fleet context in any
        # REST version (the SDK methods have no context_names argument), so
        # the context defaulted for fleet members above must not be sent.
        # A read the array refuses is reported as such: the policy cannot be
        # created, so "does not exist" would send the user the wrong way.
        if task_context and LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(versions):
            _refuse_context_of_another_array(module, blade, task_context, versions)
        policy, new_policy = _find_policies(
            module,
            blade.get_network_access_policies,
            "network access policy",
            {},
            renaming,
        )
        if renaming:
            if _rename_needed(module, "network access policy", policy, new_policy):
                rename_network_access_policy(module, blade)
        elif policy and state == "present":
            if module.params["before_rule"]:
                res = blade.get_network_access_policies_rules(
                    policy_names=[module.params["name"]],
                    names=[
                        module.params["name"] + "." + str(module.params["before_rule"])
                    ],
                )
                if res.status_code != 200:
                    module.fail_json(
                        msg="Rule index {0} does not exist.".format(
                            module.params["before_rule"]
                        )
                    )
            update_network_access_policy(module, blade)
        elif state == "present":
            create_network_access_policy(module, blade)
        elif state == "absent" and policy:
            delete_network_access_policy(module, blade)
        elif state == "copy":
            module.fail_json(msg="Network access policies cannot be copied")
    elif module.params["policy_type"] == "worm":
        if LooseVersion(WORM_POLICY_API_VERSION) > LooseVersion(versions):
            module.fail_json(
                msg=(
                    "Minimum FlashBlade REST version required: {0}".format(
                        WORM_POLICY_API_VERSION
                    )
                )
            )
        if state != "absent":
            # the autocommit options decide nothing for a removal
            _check_worm_autocommit_version(module, versions)
        if not HAS_PYPURECLIENT:
            module.fail_json(msg="py-pure-client sdk is required for this module")
        policy, new_policy = _find_policies(
            module, blade.get_worm_data_policies, "WORM data policy", ctx, renaming
        )
        if renaming:
            if _rename_needed(module, "WORM data policy", policy, new_policy):
                rename_worm_data_policy(module)
        elif policy and state == "present":
            update_worm_data_policy(module, blade)
        elif state == "present":
            create_worm_data_policy(module, blade)
        elif state == "absent" and policy:
            delete_worm_data_policy(module, blade, policy)
        elif state == "copy":
            copy_policy(module, blade, policy)
    else:
        if not HAS_PYPURECLIENT:
            module.fail_json(msg="py-pure-client sdk is required for this module")
        if state == "present":
            # Only an attach can cross a realm boundary. With state=absent a
            # member of another scope is simply not attached: nothing to do.
            _check_member_realms(module)
        policy, new_policy = _find_policies(
            module, blade.get_policies, "snapshot policy", ctx, renaming
        )
        if renaming:
            if _rename_needed(module, "snapshot policy", policy, new_policy):
                rename_snap_policy(module, blade)
        elif not policy and state == "present":
            create_snap_policy(module, blade)
        elif policy and state == "present":
            update_snap_policy(module, blade)
        elif policy and state == "absent":
            if module.params["filesystem"] or module.params["replica_link"]:
                update_snap_policy(module, blade)
            else:
                delete_snap_policy(module, blade, policy)
        elif state == "copy":
            copy_policy(module, blade, policy)

    module.exit_json(changed=False)


if __name__ == "__main__":
    main()
