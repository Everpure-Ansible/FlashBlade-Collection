#!/usr/bin/python
# -*- coding: utf-8 -*-

# (c) 2019, Simon Dodsley (simon@everpuredata.com)
# GNU General Public License v3.0+ (see COPYING or
# https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function

__metaclass__ = type

ANSIBLE_METADATA = {
    "metadata_version": "1.1",
    "status": ["preview"],
    "supported_by": "community",
}

DOCUMENTATION = r"""
---
module: purefb_info
version_added: '1.0.0'
short_description: Collect information from Everpure FlashBlade
description:
  - Collect information from a Everpure FlashBlade running the
    Purity//FB operating system. By default, the module will collect basic
    information including hosts, host groups, protection
    groups and volume counts. Additional information can be collected
    based on the configured set of arguements.
author:
  - Everpure Ansible Team (@sdodsley) <pure-ansible-team@everpuredata.com>
options:
  gather_subset:
    description:
      - When supplied, this argument will define the information to be collected.
        Possible values for this include all, minimum, config, performance,
        capacity, network, subnets, lags, filesystems, snapshots, buckets,
        replication, policies, arrays, accounts, admins, ad, kerberos,
        drives, servers, fleet, realms, clients, locks, support,
        legal_holds, connections, telemetry and software.
      - The C(accounts) subset also returns C(object_store_roles), the
        object store roles with their maximum session duration, PRN,
        trusted entities and attached access policies, on REST API 2.17
        and later. Roles of an account in a realm are keyed
        C(realm::account/role).
      - The C(performance) subset reports array-wide performance per protocol
        (C(aggregate), C(http), C(s3), C(nfs), C(smb)), the protocol-specific
        operation breakdowns (C(nfs_ops), C(s3_ops), C(http_ops)), replication
        performance (array-wide, per array connection and per target under
        C(replication)) and point-in-time per-object samples keyed by name
        under C(filesystems) and C(buckets). The array gives these samples
        for ten file systems or ten buckets per request, so an array that
        holds more of them is asked once for every ten. Destroyed file
        systems and buckets have no sample.
      - The C(filesystems) subset reports the space of every file system
        under the names the C(buckets) entries use, C(data_reduction) (the
        data reduction ratio), C(snapshot_space), C(total_physical_space),
        C(unique_space) and C(virtual_space), with
        C(total_provisioned_space), C(available_provisioned_space),
        C(available_ratio), C(destroyed_space) and
        C(destroyed_virtual_space) on REST API 2.11 or later,
        C(shared_space) on 2.15 or later and C(total_used_space) on 2.16
        or later. The C(buckets) and C(accounts) entries add
        C(shared_space) and C(total_used_space), and the C(aggregate),
        C(file-system) and C(object-store) blocks of the C(capacity)
        subset add C(total_used), from the same REST versions. These
        figures are left out on an array whose REST version does not have
        them and are C(null) when the array reports no value. Each block
        of the C(capacity) subset holds the figures of its own array space
        read.
      - The C(clients) subset lists per-client NFS and S3 performance from
        the array's client sample. Clients are reported as C(IP:PORT) and
        each list is capped at the first 100 entries the array returns.
        Sampling takes several seconds per protocol and S3 clients are
        listed per connection, so this subset is not part of C(all) and
        must be requested explicitly. S3 client performance requires
        REST 2.18 (Purity//FB 4.6.0) and is reported empty on older arrays.
      - The C(legal_holds) subset lists every file legal hold with its
        description, realms and the paths it is currently applied to.
        Requires REST API 2.17 or later and is skipped on older arrays.
      - The C(network) subset also reports the physical network connectors
        as C(network_connectors), their latest performance sample (including
        the blade network interfaces) as C(network_connector_performance)
        and the RoCE congestion control settings as
        C(network_connector_settings) on Purity//FB with REST API version
        2.17 or higher, and the LLDP neighbours of the ports as
        C(lldp_neighbors) with REST API version 2.20 or higher.
      - The C(connections) subset returns the current TCP connections of
        the array as C(connections) on Purity//FB with REST API version
        2.18 or higher. The table changes with every call and can be large,
        so it is not included in C(all) and has to be requested explicitly.
      - The C(telemetry) subset (REST 2.29+) reports telemetry targets,
        telemetry metrics policies with their rules, targets and member
        arrays, and the metrics collections with their default and
        supported resolutions.
      - The C(software) subset reports the Purity//FB versions the array can
        upgrade to, the software packages and bundles on the array, the
        upgrade check tasks, software patches, and the software installations
        with their steps. Checks, installations and steps are keyed by ID
        because their names repeat. Times are reported as the array returns
        them.
      - The C(support) subset reports the retained support diagnostics runs
        and the diagnostics tool settings on REST API 2.16 or later, and a
        summary of the system manifest on REST API 2.26 or later. The
        per-test results of a run are returned by the
        purefb_support_diagnostics module.
      - The C(filesystems) subset surfaces the legacy file system keys
        C(nfs_rules), C(export_policy), C(smb_client_policy) and
        C(smb_share_policy). Purity//FB marks the underlying fields as
        deprecated in favour of File System Exports, so these keys may
        return C(null) in future releases. Read export policy
        assignments from the per-filesystem C(file_system_exports)
        list (and the top-level C(file_system_exports) view under
        C(subset=filesystems)/C(subset=all)) instead. These keys will
        be removed from this module in 2.0.0.
      - The C(admins) subset also returns the array's public keys under
        C(public_keys) (name, algorithm, key size, key text and the SSH
        certificate authority policies that use each key) on
        Purity//FB 4.4.2 / REST API 2.14 or later.
      - The C(filesystems) subset also returns a top-level C(junctions)
        dictionary of file system junctions, keyed by junction name with
        the origin and destination file systems, the junction path and
        the junction status. Requires REST API 2.25 (Purity//FB 4.8.0+).
        The file systems of a junction in a realm are reported with the
        realm prefix, as C(realm::filesystem).
      - On arrays running REST 2.25 or later (Purity//FB 4.8.0) the
        C(policies) subset adds C(quota_policies), the user-group quota
        policies with their rules and attached file systems, and the
        C(filesystems) subset adds C(quota_policy) and C(policy_quotas)
        to every file system, the attached quota policy and the per-user
        and per-group usage with the policy rule limiting each. Both are
        omitted on older arrays. A quota policy in a realm is keyed
        C(realm::policy) and lists its file systems as
        C(realm::filesystem).
      - The C(arrays) subset reports C(connection_paths) for every array
        connection, one entry per network path with its C(source),
        C(destination), C(status), C(status_details) and C(type).
      - The C(policies) subset reports C(members) for every policy
        (Purity//FB REST 2.2 or later), each with the member C(name) and
        C(resource_type); replica link members also carry a C(link) with
        the local and remote file systems. Snapshot policies in
        C(snapshot_policies) carry the same C(members). TLS policies
        report C(array_wide), true when the policy applies to the array
        as a whole. Every policy entry reports C(realms), the names of
        the realms the policy belongs to, which is empty for an
        array-level policy. The file systems of a WORM data policy in a
        realm are reported as C(realm::filesystem), in
        C(worm_data_policies) and in C(members).
      - The C(minimum) subset key C(network_access_protocol) holds the
        name of the array network access policy and is misspelt. Use
        C(network_access_policy) instead; the misspelt key is kept for
        backwards compatibility and will be removed in 2.0.0.
      - The C(admins) subset also returns the cached remote administrators
        under C(admin_cache). The C(config) subset also returns
        C(certificate_uses) and, on Purity//FB 3.2.3 / REST API 2.1 or
        later, C(rapid_data_locking).
      - The C(policies) subset also returns C(management_access_policies)
        with their rules and members on Purity//FB 4.6.1 / REST API 2.19
        or later, C(management_authentication_policies) on 4.6.5 / 2.22
        or later and C(management_access_roles) on 4.8.1 / 2.26 or later.
      - The C(fleet) subset adds the operating system, version, model,
        API versions and topology group of each fleet member and also
        returns C(presets) and C(workloads) on Purity//FB 4.6.7 / REST
        API 2.23 or later (workload space and performance from 4.8.8 /
        2.30), C(tgroups) on 4.8.1 / 2.26 or later and
        C(storage_class_members) on 4.8.3 / 2.27 or later. The C(realms)
        subset also returns C(realm_connections), C(remote_realms) and
        C(realm_connection_keys) on 4.8.0 / 2.25 or later.
        C(realm_connection_keys) lists, per realm, when each outstanding
        realm connection key was created and when it expires, never the
        key itself. All of these are read from the local array
        only. C(fleet), its member detail, C(presets), C(workloads) and
        C(tgroups) are empty on an array that is not in a fleet and when
        the credentials used lack the fleet rights those endpoints require;
        C(storage_class_members) lists the local array itself when it is
        not in a fleet; C(realm_connections) and C(remote_realms) are
        empty when no realm is connected.
      - An object in a realm is reported under its realm-qualified name,
        C(realm::name), next to the array-level objects, and an array-level
        object of the same name is an entry of its own. A file system is
        keyed C(realm::filesystem), its snapshots
        C(realm::filesystem.suffix), a bucket C(realm::bucket), its
        policies C(realm::bucket/access-policy) and
        C(realm::bucket/cors-policy), an account C(realm::account), its
        roles and access policies C(realm::account/name), its export
        C(realm::server::realm::account), and servers, policies,
        certificates, legal holds and local directory services likewise.
        The users of an account are listed inside its entry, each with
        its access keys. A key reports C(name), the name of the key on
        the array, which carries the realm prefix for a user of an
        account in a realm, and C(access_key_id), the access key ID,
        which never does. The secret access key is never returned. A
        snapshot of a file system in a realm reports the realm as its
        C(source) and C(source_location), and the rules of a bucket
        access policy name their bucket without the realm.
      - File systems, object store accounts, account exports, virtual
        hosts, certificates, DNS configurations, Active Directory
        accounts and object store remote credentials report C(realms),
        the names of the realms the object belongs to, as servers, legal
        holds and policies do. The list is empty for an array-level
        object.
      - Every realm of the C(realms) subset reports C(qos_policy), the
        name of the QoS policy the realm is a member of, on Purity//FB
        4.6.3 / REST API 2.20 or later. It is C(null) for a realm
        without a QoS policy, on an older array, and for an
        administrator limited to a realm, to whom the array shows no
        QoS policy.
      - The counters of the C(minimum) subset count what the credentials
        in use can see. For an administrator of the array that includes
        the objects in every realm; an administrator limited to a realm
        gets the counts of that realm, which include the array-level
        objects the array shows it, such as the built-in policies.
      - The C(config) subset reports every directory service under its
        full name in C(directory_services). The directory services of the
        array keep their keys C(management_directory_service),
        C(nfs_directory_service) and C(smb_directory_service); the one of
        a server is named C(server_nfs), or C(realm::server_nfs) for a
        server in a realm. On REST API 2.24 or later
        C(local_directory_services) lists the local directory services
        by name with their domain, server and realms, their C(users)
        (UID, SID, whether enabled and built in, primary group and
        groups) and their C(groups) (GID, SID, whether built in, and
        members with their type). C(saml2_idps) lists every SAML2
        identity provider by name; C(saml2sso) holds the first one the
        array lists.
      - A file system that is eradicated while the C(filesystems) subset
        is gathered keeps the entry of its listing and is reported
        without quotas.
      - The array refuses the reads the credentials in use are not allowed
        to make. An administrator whose access is limited to a realm is
        refused the array-wide reads (hardware, array space and
        performance, support, software and so on), and a custom role is
        refused every read it does not grant. The entries built from a
        refused read are returned empty or null instead of failing the
        module, and one warning names the sections of C(purefb_info)
        that hold such entries. The same warning names, with the message
        of the array, the keytabs, which the array fails to list for an
        administrator limited to a realm, and every other read that the
        array fails. The entries built from a failed read are returned
        empty or null instead of failing the module, so the data of its
        section is empty or, where other reads add to it, incomplete. A
        failed read of the local directory services or of the user and
        group quotas of a file system is the exception and fails the
        module with the message of the array. An answer that carries no
        list of items is reported as a failed read. A read that cannot
        be completed, because the array gives no answer or a later page
        of a listing cannot be fetched, fails the module with the reason.
        The read of a feature that is not set up is not
        named. That holds for the RoCE congestion control settings, and
        for the link aggregation groups when the array answers their
        read with a client error, as an array in Layer 3 (BGP) mode
        does. A run in which the array serves every read gives no
        warning.
    required: false
    type: list
    elements: str
    default: minimum
notes:
  - A read that the array refuses or fails does not fail the module. The
    entries built from it are returned empty or C(null) and one warning
    names the sections or the reads concerned, so an empty entry shows
    that nothing is configured only when the task gave no such warning.
    The description of C(gather_subset) names the reads whose failure
    fails the module.
extends_documentation_fragment:
  - everpure.flashblade.everpure.fb
"""

EXAMPLES = r"""
- name: collect default set of info
  everpure.flashblade.purefb_info:
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641
  register: blade_info
- name: show default information
  debug:
    msg: "{{ blade_info['purefb_info']['default'] }}"

- name: collect configuration and capacity info
  everpure.flashblade.purefb_info:
    gather_subset:
      - config
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641
  register: blade_info
- name: show config information
  debug:
    msg: "{{ blade_info['purefb_info']['config'] }}"

- name: collect all info
  everpure.flashblade.purefb_info:
    gather_subset:
      - all
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641
  register: blade_info
- name: show all information
  debug:
    msg: "{{ blade_info['purefb_info'] }}"

- name: collect per-client performance (opt-in, not part of all)
  everpure.flashblade.purefb_info:
    gather_subset:
      - clients
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641
  register: blade_info
- name: show NFS client performance
  debug:
    msg: "{{ blade_info['purefb_info']['clients']['nfs'] }}"

- name: collect network connectors, LLDP neighbours and TCP connections
  everpure.flashblade.purefb_info:
    gather_subset:
      - network
      - connections
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641
  register: blade_info
- name: show which switch port each uplink is cabled to
  debug:
    msg: "{{ blade_info['purefb_info']['lldp_neighbors'] }}"

- name: collect the file systems
  everpure.flashblade.purefb_info:
    gather_subset:
      - filesystems
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641
  register: blade_info
- name: show the file systems of realm realm1
  debug:
    msg: >-
      {{ blade_info['purefb_info']['filesystems'] | dict2items
         | selectattr('key', 'match', '^realm1::') | items2dict }}
"""

RETURN = r"""
purefb_info:
  description:
    - Returns the information collected from the FlashBlade.
    - The entries built from a read that the array refused or failed are
      empty or C(null), and the warning of the task names the sections or
      the reads concerned. See the description of C(gather_subset).
  returned: always
  type: dict
  contains:
    network_connectors:
      description:
        - Physical network connectors keyed by connector name, with the
          connector type, lane speed, lanes per port, port count, port
          speed and transceiver type.
      returned: network subset on Purity//FB with REST API 2.17 or higher
      type: dict
      version_added: '1.30.0'
    network_connector_performance:
      description:
        - Latest performance sample of every network connector and blade
          network interface keyed by name, with the link aggregation group,
          throughput, error, flow control and RDMA counters.
      returned: network subset on Purity//FB with REST API 2.17 or higher
      type: dict
      version_added: '1.30.0'
    network_connector_settings:
      description:
        - RoCE congestion control settings of the network connectors keyed
          by settings name. Empty until RoCE congestion control has been
          enabled on the array.
      returned: network subset on Purity//FB with REST API 2.17 or higher
      type: dict
      version_added: '1.30.0'
    lldp_neighbors:
      description:
        - LLDP neighbours keyed by local port name. A port can see more
          than one neighbour, so each port holds a list of its neighbours
          in the order the array reports them, each with the neighbour
          chassis identity, management addresses, capabilities and the
          neighbour port.
      returned: network subset on Purity//FB with REST API 2.20 or higher
      type: dict
      version_added: '1.30.0'
    connections:
      description:
        - Current TCP connections of the array with state, local and remote
          address and port, and sample time. Not part of the C(all) subset.
      returned: connections subset on Purity//FB with REST API 2.18 or higher
      type: list
      elements: dict
      version_added: '1.30.0'
    realm_connection_keys:
      description:
        - Outstanding realm connection keys keyed by realm name. Each key is
          listed with the time it was created and the time it expires, in
          milliseconds since the UNIX epoch. The key itself is not returned.
      returned: realms subset on Purity//FB with REST API 2.25 or higher
      type: dict
      version_added: '1.30.0'
"""


from ansible.module_utils.basic import AnsibleModule
from ansible_collections.everpure.flashblade.plugins.module_utils.purefb import (
    get_system,
    purefb_argument_spec,
)
from ansible_collections.everpure.flashblade.plugins.module_utils.version import (
    LooseVersion,
)
from ansible_collections.everpure.flashblade.plugins.module_utils.common import (
    get_rest_api_version,
)
from ansible_collections.everpure.flashblade.plugins.module_utils.time_utils import (
    milliseconds_to_time,
)
from datetime import datetime, timezone
import json
import time

KMIP_API_VERSION = "2.1"
POLICY_MEMBERS_API_VERSION = "2.2"
DRIVES_API_VERSION = "2.5"
SECURITY_API_VERSION = "2.7"
BUCKET_API_VERSION = "2.8"
SMB_CLIENT_API_VERSION = "2.10"
# Space figures by the REST version that first reports them. The data
# reduction ratio and the snapshot, total physical, unique and virtual
# figures are part of every REST version. total_provisioned is reported for
# buckets and object store accounts from SPACE_PROVISIONED_API_VERSION and
# for file systems and the array from SPACE_API_VERSION, the version of
# available_provisioned, available_ratio, destroyed and destroyed_virtual.
SPACE_PROVISIONED_API_VERSION = "2.8"
SPACE_API_VERSION = "2.11"
SPACE_SHARED_API_VERSION = "2.15"
SPACE_TOTAL_USED_API_VERSION = "2.16"
PUBLIC_API_VERSION = "2.12"
NAP_API_VERSION = "2.13"
RA_DURATION_API_VERSION = "2.14"
PUBLIC_KEYS_API_VERSION = "2.14"
SSH_CA_API_VERSION = "2.14"
SMTP_ENCRYPT_API_VERSION = "2.15"
WORM_API_VERSION = "2.15"
SERVERS_API_VERSION = "2.16"
PASSWORD_POLICY_API_VERSION = "2.16"
MAINTENANCE_API_VERSION = "2.16"
FLEET_API_VERSION = "2.17"
TLS_API_VERSION = "2.17"
LEGAL_HOLD_API_VERSION = "2.17"
EDGE_API_VERSION = "2.18"
OIDC_API_VERSION = "2.17"
CLIENTS_S3_API_VERSION = "2.18"
FS_STORAGE_CLASS_API_VERSION = "2.17"
OBJECT_ROLES_API_VERSION = "2.17"
REALMS_API_VERSION = "2.19"
MAP_API_VERSION = "2.19"
S3_EXPORT_API_VERSION = "2.20"
ADMIN_TYPE_API_VERSION = "2.24"
# From REST 2.29 (Purity//FB 4.8.6) a WORM data policy carries commit_mode and
# the autocommit configuration.
WORM_AUTOCOMMIT_API_VERSION = "2.29"
REALM_DEFAULTS_API_VERSION = "2.20"
REALM_QOS_API_VERSION = "2.20"
SUPPORT_DIAGNOSTICS_API_VERSION = "2.16"
SUPPORT_DIAGNOSTICS_SETTINGS_API_VERSION = "2.24"
EVICTION_API_VERSION = "2.21"
# /network-interfaces/connectors, its performance and settings views
CONNECTORS_API_VERSION = "2.17"
# /network-interfaces/network-connection-statistics
NETSTAT_API_VERSION = "2.18"
# /network-interfaces/neighbors (LLDP)
NEIGHBOR_API_VERSION = "2.20"
# Counters of every /network-interfaces/connectors/performance row. The flow
# control and RDMA counters have been part of the model since REST 2.17.
CONNECTOR_PERFORMANCE_FIELDS = (
    "received_bytes_per_sec",
    "received_packets_per_sec",
    "transmitted_bytes_per_sec",
    "transmitted_packets_per_sec",
    "other_errors_per_sec",
    "total_errors_per_sec",
    "received_crc_errors_per_sec",
    "received_frame_errors_per_sec",
    "transmitted_carrier_errors_per_sec",
    "transmitted_dropped_errors_per_sec",
    "flow_control_received_congestion_packets_per_sec",
    "flow_control_received_discarded_packets_per_sec",
    "flow_control_received_lossless_bytes_per_sec",
    "flow_control_received_pause_frames_per_sec",
    "flow_control_transmitted_congestion_packets_per_sec",
    "flow_control_transmitted_discarded_packets_per_sec",
    "flow_control_transmitted_lossless_bytes_per_sec",
    "flow_control_transmitted_pause_frames_per_sec",
    "rdma_received_req_cqe_errors_per_sec",
    "rdma_received_sequence_errors_per_sec",
    "rdma_transmitted_local_ack_timeout_errors_per_sec",
    "time",
)
NEIGHBOR_CAPABILITIES = (
    "bridge",
    "router",
    "repeater",
    "station_only",
    "telephone",
    "wlan_access_point",
    "docsis_cable_device",
)
MGMT_AUTH_API_VERSION = "2.22"
WORKLOAD_API_VERSION = "2.23"
LOCAL_DS_API_VERSION = "2.24"
REALM_CONNECTION_API_VERSION = "2.25"
MAP_ROLES_API_VERSION = "2.26"
TGROUP_API_VERSION = "2.26"
STORAGE_CLASS_API_VERSION = "2.27"
WORKLOAD_METRICS_API_VERSION = "2.30"
JUNCTION_API_VERSION = "2.25"
TELEMETRY_API_VERSION = "2.29"
QUOTA_POLICY_API_VERSION = "2.25"
SOFTWARE_CHECK_API_VERSION = "2.16"
SOFTWARE_BUNDLE_API_VERSION = "2.24"
SOFTWARE_API_VERSION = "2.30"
MANIFEST_API_VERSION = "2.26"


def _bytes_to_human(bytes_number):
    if bytes_number:
        labels = ["B/s", "KB/s", "MB/s", "GB/s", "TB/s", "PB/s"]
        i = 0
        double_bytes = bytes_number
        while i < len(labels) and bytes_number >= 1024:
            double_bytes = bytes_number / 1024.0
            i += 1
            bytes_number = bytes_number / 1024
        return str(round(double_bytes, 2)) + " " + labels[i]
    return None


def _reference_names(references):
    """Return the names in a list of references (None or empty gives [])"""
    return [
        reference.name
        for reference in (references or [])
        if getattr(reference, "name", None)
    ]


def _realm_names(resource):
    """Names of the realms a resource reports ([] outside a realm)"""
    realms = getattr(resource, "realms", None)
    if not isinstance(realms, list):
        return []
    return [_ref_name(realm) for realm in realms]


def _realm_qualified(name, owner):
    """Return ``name`` carrying the realm prefix of ``owner``

    The array reports some references (the file systems of a junction, the
    file system of a policy attachment) by their bare name even when the
    object lives in a realm. An object in a realm only references objects
    of its own realm, so the prefix of the owner's name is the realm of the
    reference. A name that already carries a prefix and a reference of an
    array-level owner are returned as they are.
    """
    if (
        isinstance(name, str)
        and isinstance(owner, str)
        and "::" in owner
        and "::" not in name
    ):
        return owner.split("::", 1)[0] + "::" + name
    return name


def _policy_name_of(reference, names_by_id):
    """Name of the listed policy a rule or member row belongs to

    Rows are attributed by policy id. The array can report the policy of a
    row by its bare name although the policy lives in a realm, and an
    array-level policy may hold that same name. A row that carries no id is
    attributed by its exact name.
    """
    policy_id = getattr(reference, "id", None)
    if names_by_id and isinstance(policy_id, str) and policy_id:
        return names_by_id.get(policy_id)
    return getattr(reference, "name", None)


def _attachment_key(reference):
    """Key of the file system of an attachment row: its id, or its name for
    a row that carries no id"""
    reference_id = getattr(reference, "id", None)
    if isinstance(reference_id, str) and reference_id:
        return reference_id
    return getattr(reference, "name", None)


def _attached_policy(attachments, fsystem):
    """Name of the policy attached to ``fsystem``, from a map of attachments

    The array can list the file system of an attachment by its bare name
    although it lives in a realm, and an array-level file system may hold
    that same name. The map is therefore keyed by file system id; a map
    keyed by name is read by name. The policy of a file system in a realm
    is in that realm.
    """
    fs_id = getattr(fsystem, "id", None)
    policy_name = None
    if isinstance(fs_id, str) and fs_id:
        policy_name = attachments.get(fs_id)
    if policy_name is None:
        policy_name = attachments.get(fsystem.name)
    return _realm_qualified(policy_name, fsystem.name)


# What the array answers to a read the identity in use may not make. An
# administrator whose access is limited to a realm gets it for every
# array-wide read (hardware, array space and performance, support, ...).
READ_REFUSED_MESSAGE = "operation not permitted"
# Reads the array fails with a server error, instead of refusing them, for
# an identity it refuses the array-wide reads.
READS_FAILING_WHEN_RESTRICTED = ("get_keytabs",)


class _RefusedRead(object):
    """Stand-in for the answer to a read the array did not serve

    It reads as a listing without items and with an unknown item count, so
    the entry built from it comes back empty or null. The status code and
    the errors of the real response are kept for the callers that check
    them.
    """

    def __init__(self, response):
        self.status_code = getattr(response, "status_code", None)
        self.errors = getattr(response, "errors", None)
        self.headers = getattr(response, "headers", None)
        self.items = []
        self.total_item_count = None


class _NoItems(object):
    """Stand-in for an answer of the array that holds no listing

    The answer to a read the array failed carries no items and no item
    count at all, so a caller that reads them without looking at the status
    code first would end in a traceback. It reads as a listing without
    items and with an unknown item count, as a refused read does, and the
    entry built from it comes back empty or null. The status code and the
    errors of the real response are kept for the callers that check them.
    An answer of status 200 that carries no list of items is the
    exception: it reports no status code, so that a caller that goes by
    the status code does not take it for a listing that holds nothing.
    ``on_read`` is called when the items or their count are read.
    """

    def __init__(self, response, on_read=None):
        self.status_code = getattr(response, "status_code", None)
        if self.status_code == 200:
            self.status_code = None
        self.errors = getattr(response, "errors", None)
        self.headers = getattr(response, "headers", None)
        self._on_read = on_read

    def _read(self, value):
        if self._on_read is not None:
            self._on_read()
        return value

    @property
    def items(self):
        return self._read([])

    @property
    def total_item_count(self):
        return self._read(None)


# What the warning of the run, or the failure of the module, says of an
# answer of status 200 that carries no list of items
NO_ITEMS_MESSAGE = "the answer holds no list of items"
# Reads made through a shared helper that reports their failure itself
READS_REPORTED_BY_THEIR_CALLER = ("get_versions",)


class _Pages(object):
    """The items of a served listing that the SDK reads page by page

    The first page comes with the answer. The SDK asks the array for the
    next one while the items are read, and raises when that request fails.
    What was read until then is part of a listing, which is neither an
    answer of the array nor a listing to report: ``failure`` makes the
    error that ends the gather from the one the SDK raised.
    """

    def __init__(self, items, failure):
        self._items = items
        self._failure = failure
        self._iterator = None

    def __iter__(self):
        return self

    def __next__(self):
        if self._iterator is None:
            self._iterator = iter(self._items)
        try:
            return next(self._iterator)
        except StopIteration:
            raise
        except Exception as error:
            raise self._failure(error)

    def __len__(self):
        return len(self._items)

    def __bool__(self):
        try:
            return len(self._items) > 0
        except TypeError:
            return True


def _sdk_error(error):
    """What the SDK raised, as its type and its text"""
    detail = str(error)
    if not detail.startswith(error.__class__.__name__):
        detail = "{0}: {1}".format(error.__class__.__name__, detail)
    return detail


def _error_messages(response):
    """The error messages of a failed response as a list of strings"""
    errors = getattr(response, "errors", None)
    if not isinstance(errors, (list, tuple)):
        return []
    return [
        error.message
        for error in errors
        if isinstance(getattr(error, "message", None), str)
    ]


def _read_failed(response):
    """True for a response that carries a status code other than 200"""
    status = getattr(response, "status_code", None)
    return isinstance(status, int) and status != 200


def _read_refused(response):
    """True when the array refused a read for lack of permission"""
    if not _read_failed(response):
        return False
    messages = _error_messages(response)
    return bool(messages) and all(
        READ_REFUSED_MESSAGE in message.lower() for message in messages
    )


def _served_without_items(response):
    """True for an answer of status 200 whose list of items is missing"""
    return (
        getattr(response, "status_code", None) == 200
        and getattr(response, "items", None) is None
    )


def _read_in_pages(response):
    """True for a served answer whose items the SDK reads as they are
    asked for, and not for one that holds them as a list"""
    return getattr(response, "status_code", None) == 200 and not isinstance(
        getattr(response, "items", None), (list, tuple)
    )


class _Unserved(object):
    """The reads of a run whose data is left out, for its one warning

    ``sections`` holds the sections of the result built from a read the
    array refused the credentials in use. ``failed`` maps a read the array
    failed for another reason, and that is reported empty all the same, to
    the message of the array.
    """

    def __init__(self):
        self.refused = False
        self.sections = set()
        self.failed = {}

    def settle(self, *sections):
        """The reads refused since the last call are those of ``sections``"""
        if self.refused:
            self.sections.update(sections)
            self.refused = False

    def warning(self):
        """The warning of the run; None when the array served every read"""
        parts = []
        if self.sections:
            parts.append(
                "The array refused reads of these sections to the credentials "
                "in use, so the data of those reads is empty: {0}.".format(
                    ", ".join(sorted(self.sections))
                )
            )
        if self.failed:
            parts.append(
                "The array failed these reads, so their data is empty or "
                "incomplete: {0}.".format(
                    ", ".join(
                        "{0} ({1})".format(name[4:].replace("_", " "), message)
                        for name, message in sorted(self.failed.items())
                    )
                )
            )
        return " ".join(parts) or None


class _Sections(dict):
    """The sections of the result, in the order they are gathered

    A section is built from the reads made since the one before it was
    stored, so the reads the array refused among them are its own.
    """

    def __init__(self, unserved):
        super(_Sections, self).__init__()
        self.unserved = unserved

    def __setitem__(self, section, value):
        self.unserved.settle(section)
        super(_Sections, self).__setitem__(section, value)

    def update(self, sections):
        self.unserved.settle(*sections)
        super(_Sections, self).update(sections)


def _guard_reads(blade):
    """Make the reads the array refuses this identity come back empty

    An administrator whose access is limited to a realm is refused the
    array-wide reads. A refused response carries no items, so the subset
    that reads it would end in a traceback. Every GET of the client is
    wrapped: a refused read answers as an empty listing, and so does a
    read the array is known to fail for such an identity. A read the
    array fails for another reason holds no listing either: it answers as
    one without items and with an unknown item count that keeps the status
    code and the errors of the array, so the callers that check them act
    on the failure as before and no other caller ends in a traceback. So
    does an answer of status 200 without a list of items, which is
    recorded as a failed read. Any other response is passed on, with its
    items guarded where the SDK reads them page by page.

    A read the SDK cannot make, or a later page it cannot fetch, is no
    answer of the array: the SDK raises, and the gather ends with the
    reason (``_ReadFailure``) instead of a traceback. The read of the REST
    versions is left to the shared helper that reports it.

    Returns the record of what was not served: the refused reads, the
    read failed for such an identity and every other read the array
    failed. A gather that ends without a failure has reported the entries
    of such a read empty, or has left them out. A query the array finds
    too wide, or that names what was removed or destroyed since it was
    listed, is not one of them: it is read again or left out on purpose.
    A query found too wide is recorded all the same once its items are
    read, which a caller that reads it again in parts does not do.
    Neither is the read of a feature that is not set up, except for a
    performance read, nor a client error for the link aggregation groups,
    which an array in Layer 3 (BGP) mode does not have. Every guarded read
    carries ``note_failed``, which records it as failed with the answer it
    is given.
    """
    probe = getattr(blade, "get_hardware", None)
    restricted = []
    unserved = _Unserved()

    def not_made(name):
        # the failure of the gather for a read the SDK could not make
        def failure(error):
            return _ReadFailure(
                "Failed to read {0}. Error: {1}".format(
                    name[4:].replace("_", " "), _sdk_error(error)
                )
            )

        return failure

    def is_restricted():
        # asked once, and only after a read that fails for a restricted
        # identity has failed
        if not restricted:
            try:
                answer = probe() if callable(probe) else None
            except Exception as error:
                raise not_made("get_hardware")(error)
            restricted.append(_read_refused(answer))
        return restricted[0]

    def failed(name, response):
        unserved.failed.setdefault(
            name, "; ".join(_error_messages(response)) or response.status_code
        )

    def guarded(name, method):
        reported_here = name not in READS_REPORTED_BY_THEIR_CALLER

        def read(*args, **kwargs):
            try:
                response = method(*args, **kwargs)
            except Exception as error:
                if not reported_here:
                    raise
                raise not_made(name)(error)
            if _read_refused(response):
                unserved.refused = True
                return _RefusedRead(response)
            if not _read_failed(response):
                if not reported_here:
                    return response
                if _served_without_items(response):
                    unserved.failed.setdefault(name, NO_ITEMS_MESSAGE)
                    return _NoItems(response)
                if _read_in_pages(response):
                    response.items = _Pages(response.items, not_made(name))
                return response
            if name in READS_FAILING_WHEN_RESTRICTED and is_restricted():
                failed(name, response)
                return _RefusedRead(response)
            if _query_too_wide(response):
                return _NoItems(response, lambda: failed(name, response))
            if not _named_object_gone(response, "destroyed") and (
                "performance" in name or not _feature_not_set_up(name, response)
            ):
                failed(name, response)
            return _NoItems(response)

        def note_failed(response):
            # for the caller left without the data of this read by the
            # failure of another one it needs first
            failed(name, response)

        read.note_failed = note_failed
        return read

    for name in dir(blade.__class__):
        method = getattr(blade, name, None) if name.startswith("get_") else None
        if callable(method):
            setattr(blade, name, guarded(name, method))
    return unserved


# What the array answers to a listing of object store users, roles or
# policy members that would cover more than one query may name: "Querying
# is only supported for a maximum of ten users or ten policies per query."
QUERY_TOO_WIDE_MESSAGE = "per query"
# Members or policies one such query may name
MEMBERSHIP_QUERY_SIZE = 10


def _query_too_wide(response):
    """True when the array refused a listing for covering too much"""
    if not _read_failed(response):
        return False
    messages = _error_messages(response)
    return bool(messages) and all(
        QUERY_TOO_WIDE_MESSAGE in message.lower() for message in messages
    )


def _named_object_gone(response, *also):
    """True when a read failed because what it names no longer exists

    ``also`` widens what the array may say, for the reads that leave a
    destroyed object out as well.
    """
    messages = _error_messages(response)
    return bool(messages) and all(
        any(text in message.lower() for text in ("does not exist",) + also)
        for message in messages
    )


# What the array answers to the read of a feature that is not set up, or
# that its hardware does not have: "Congestion control is not enabled.",
# "Congestion control is not supported on component ...".
FEATURE_NOT_SET_UP_MESSAGES = ("not enabled", "not supported")
# Reads the array answers with a client error, whatever its message, where
# it does not have what they list: an array in Layer 3 (BGP) mode has no
# link aggregation groups.
READS_OF_AN_ABSENT_FEATURE = ("get_link_aggregation_groups",)


def _feature_not_set_up(name, response):
    """True when read ``name`` failed because the array does not run the
    feature it reads"""
    if not _read_failed(response):
        return False
    if name in READS_OF_AN_ABSENT_FEATURE and response.status_code < 500:
        return True
    messages = _error_messages(response)
    return bool(messages) and all(
        any(text in message.lower() for text in FEATURE_NOT_SET_UP_MESSAGES)
        for message in messages
    )


def _listing_in_tens(read, key, values, strict=True):
    """Rows of a membership listing, read for ten values of ``key`` at a time

    For a listing the array refuses to give in one query. One value that no
    longer exists fails the query of its ten, which are then read one by
    one; a policy or member removed since it was listed is skipped. Any
    other failed read is passed on, or skipped when ``strict`` is false.
    """
    rows = []
    for start in range(0, len(values), MEMBERSHIP_QUERY_SIZE):
        chunk = values[start : start + MEMBERSHIP_QUERY_SIZE]
        res = read(**{key: chunk})
        if not _read_failed(res):
            rows.extend(res.items)
            continue
        for value in chunk:
            res = read(**{key: [value]})
            if _read_failed(res) and (_named_object_gone(res) or not strict):
                continue
            rows.extend(res.items)
    return rows


def _first_item(response):
    """First item of a listing, or None when it holds none"""
    items = list(response.items)
    return items[0] if items else None


def _listed(response):
    """Number of items a listing holds; None when the array refused or
    failed the read"""
    if isinstance(response, _RefusedRead):
        return None
    if isinstance(response, _NoItems):
        return response.total_item_count
    return len(response.items)


class _ReadFailure(Exception):
    """A read the array failed and the gather cannot do without

    main() fails the module with the message it carries.
    """


def _served_items(response, what):
    """Items of a read, ``what`` being what it reads

    A read the array refused the identity in use holds none. Any other
    failed read is reported with the message of the array; it is never
    taken for an empty listing, and neither is an answer that carries no
    list of items.
    """
    if not _read_failed(response):
        if isinstance(response, _NoItems):
            raise _ReadFailure(
                "Failed to read {0}. Error: {1}".format(what, NO_ITEMS_MESSAGE)
            )
        return list(response.items)
    if isinstance(response, _RefusedRead) or _read_refused(response):
        return []
    raise _ReadFailure(
        "Failed to read {0}. Error: {1}".format(
            what, "; ".join(_error_messages(response)) or response.status_code
        )
    )


def _items_of_named(response, what):
    """Items of a read that names one object, ``what`` being what it reads

    The object can be removed between the listing that named it and this
    read. The array then answers that it does not exist, and the read
    holds no items.
    """
    if _read_failed(response) and _named_object_gone(response):
        return []
    return _served_items(response, what)


def _name_realm(name):
    """Realm a realm-qualified name places its object in; None otherwise"""
    if isinstance(name, str) and "::" in name:
        return name.split("::", 1)[0]
    return None


def _policy_realms(policy):
    """Names of the realms of a policy

    The array reports no realm for the object store access policies of an
    account in a realm, nor for the access and cross-origin resource
    sharing policies of a bucket in a realm. Their name carries the realm.
    """
    realms = _realm_names(policy)
    if not realms:
        realm = _name_realm(getattr(policy, "name", None))
        if realm:
            realms = [realm]
    return realms


def _credential_realms(credential):
    """Names of the realms of an object store remote credential

    The name of a credential in a realm is ``remote/realm::name``. It
    gives the realm of a credential the array lists without one.
    """
    realms = _realm_names(credential)
    if not realms:
        name = getattr(credential, "name", None)
        if isinstance(name, str):
            realm = _name_realm(name.rpartition("/")[2])
            if realm:
                realms = [realm]
    return realms


def generate_directory_service_roles_dict(blade, api_version):
    """Return the directory service role mappings

    ``role`` is null for a mapping with no, several, or a custom management
    access policy, so it is read through getattr. The policy names are
    reported from REST 2.19, where the array exposes them.
    """
    roles_info = {}
    report_policies = LooseVersion(MAP_API_VERSION) <= LooseVersion(api_version)
    for ds_role in list(blade.get_directory_services_roles().items):
        roles_info[ds_role.name] = {
            "group": getattr(ds_role, "group", None),
            "group_base": getattr(ds_role, "group_base", None),
            "role": getattr(getattr(ds_role, "role", None), "name", None),
        }
        if report_policies:
            roles_info[ds_role.name]["management_access_policies"] = _reference_names(
                getattr(ds_role, "management_access_policies", None)
            )
    return roles_info


def _maintenance_window_list(blade):
    """Return the open maintenance window as a one-item list, or []"""
    windows = []
    res = blade.get_maintenance_windows()
    if res.status_code == 200:
        for window in list(res.items):
            windows.append(
                {
                    "name": window.name,
                    "created": datetime.fromtimestamp(
                        int(window.created) / 1000
                    ).strftime("%Y-%m-%d %H:%M:%S"),
                    "expires": datetime.fromtimestamp(
                        int(window.expires) / 1000
                    ).strftime("%Y-%m-%d %H:%M:%S"),
                }
            )
    return windows


def _reference_name(obj, field):
    """Name held by a reference field the SDK returns as a dict or an object."""
    ref = getattr(obj, field, None)
    if isinstance(ref, dict):
        return ref.get("name") or None
    return getattr(ref, "name", None) or None


# Counters of the default subset with the policy types they count, as the
# array names the types in its listing of every policy. The REST reference
# names two of them differently.
POLICY_COUNTERS = (
    ("snapshot_policies", ("snapshot",)),
    ("access_policies", ("object-store-access", "object-access")),
    ("nfs_policies", ("nfs-export", "nfs")),
    ("smb_share_policies", ("smb-share",)),
    ("smb_client_policies", ("smb-client",)),
    ("network_policies", ("network-access",)),
    ("worm_policies", ("worm-data",)),
    ("telemetry_metrics_policies", ("telemetry-metrics",)),
)


def _support_time(support, field):
    """A time of the support record as a string; None when the array
    reports none"""
    stamp = getattr(support, field, None)
    if stamp is None:
        return None
    return datetime.fromtimestamp(int(stamp) / 1000).strftime("%Y-%m-%d %H:%M:%S")


def generate_default_dict(blade):
    default_info = {}
    # NOTE(latent bug): this previously read list(blade.get_versions().items)[0]
    # - a single version string - so the SECURITY/NAP/RA_DURATION gates below
    # were substring checks that could never match as intended. The
    # get_rest_api_version()/LooseVersion migration makes these gates evaluate
    # correctly, so the gated sections can now appear where they never did.
    api_version = get_rest_api_version(blade)
    # The array record is refused to an identity whose role does not grant
    # it; the entries read from it are then null.
    defaults = _first_item(blade.get_arrays())
    default_info["flashblade_name"] = getattr(defaults, "name", None)
    default_info["purity_version"] = getattr(defaults, "version", None)
    # the login (MOTD) banner, so purefb_banner changes can be read back
    default_info["banner"] = getattr(defaults, "banner", None)
    default_info["filesystems"] = blade.get_file_systems().total_item_count
    default_info["snapshots"] = blade.get_file_system_snapshots().total_item_count
    default_info["buckets"] = blade.get_buckets().total_item_count
    default_info["object_store_users"] = blade.get_object_store_users().total_item_count
    default_info["object_store_accounts"] = (
        blade.get_object_store_accounts().total_item_count
    )
    default_info["blades"] = blade.get_blades().total_item_count
    default_info["certificates"] = blade.get_certificates().total_item_count
    default_info["total_capacity"] = getattr(
        _first_item(blade.get_arrays_space()), "capacity", None
    )
    default_info["api_versions"] = api_version
    default_info["policies"] = blade.get_policies_all().total_item_count
    # Count policies by type
    all_policies = list(blade.get_policies_all().items)
    for counter, policy_types in POLICY_COUNTERS:
        default_info[counter] = sum(
            1 for p in all_policies if p.policy_type in policy_types
        )
    default_info["certificate_groups"] = blade.get_certificate_groups().total_item_count
    default_info["fs_replicas"] = blade.get_file_system_replica_links().total_item_count
    default_info["remote_credentials"] = (
        blade.get_object_store_remote_credentials().total_item_count
    )
    default_info["bucket_replicas"] = blade.get_bucket_replica_links().total_item_count
    default_info["connected_arrays"] = blade.get_array_connections().total_item_count
    default_info["targets"] = blade.get_targets().total_item_count
    default_info["kerberos_keytabs"] = blade.get_keytabs().total_item_count
    default_info["syslog_servers"] = _listed(blade.get_syslog_servers())
    default_info["object_store_virtual_hosts"] = _listed(
        blade.get_object_store_virtual_hosts()
    )
    default_info["api_clients"] = _listed(blade.get_api_clients())
    idle_timeout = getattr(defaults, "idle_timeout", None)
    default_info["idle_timeout"] = (
        int(idle_timeout / 60000) if idle_timeout is not None else None
    )
    # The EULA, the admin settings and the support settings are array-wide:
    # an identity the array refuses them to gets null or empty entries, and
    # so does a read of them that the array fails.
    eula = _first_item(blade.get_arrays_eula())
    if eula is None:
        default_info["EULA"] = None
    elif getattr(getattr(eula, "signature", None), "accepted", None):
        default_info["EULA"] = "Signed"
    else:
        default_info["EULA"] = "Not Signed"
    admin_settings = _first_item(blade.get_admins_settings())
    default_info["max_login_attempts"] = getattr(
        admin_settings, "max_login_attempts", None
    )
    default_info["min_password_length"] = getattr(
        admin_settings, "min_password_length", None
    )
    if getattr(admin_settings, "lockout_duration", None):
        default_info["lockout_duration"] = (
            str(admin_settings.lockout_duration / 1000) + " seconds"
        )
    default_info["smb_mode"] = getattr(defaults, "smb_mode", None)
    default_info["timezone"] = getattr(defaults, "time_zone", None)
    default_info["product_type"] = getattr(defaults, "product_type", "Unknown")
    if LooseVersion(SECURITY_API_VERSION) <= LooseVersion(api_version):
        # read defensively: the array does not report its encryption
        # settings to every identity
        dar = getattr(getattr(defaults, "encryption", None), "data_at_rest", None)
        default_info["encryption"] = {
            "data_at_rest_enabled": getattr(dar, "enabled", None),
            "data_at_rest_algorithms": getattr(dar, "algorithms", None),
            "data_at_rest_entropy_source": getattr(dar, "entropy_source", None),
        }
        keys = list(blade.get_support_verification_keys().items)
        default_info["support_keys"] = {}
        for key in keys:
            keyname = key.name
            default_info["support_keys"][keyname] = {key.verification_key}
        default_info["security_update"] = getattr(defaults, "security_update", None)
    if LooseVersion(NAP_API_VERSION) <= LooseVersion(api_version):
        default_info["network_access_protocol"] = getattr(
            getattr(defaults, "network_access_policy", None), "name", "None"
        )
        # the key above is misspelt; it is kept for backwards compatibility
        default_info["network_access_policy"] = default_info["network_access_protocol"]
    ra_info = _first_item(blade.get_support())
    default_info["remote_assist"] = {}
    if ra_info is not None:
        # a setting the array left out of the record reads as null
        ra_active = getattr(ra_info, "remote_assist_active", None)
        ra_expires = ra_opened = None
        if ra_active:
            ra_expires = _support_time(ra_info, "remote_assist_expires")
            ra_opened = _support_time(ra_info, "remote_assist_opened")
        default_info["remote_assist"] = {
            "phonehome_enabled": getattr(ra_info, "phonehome_enabled", None),
            "proxy": getattr(ra_info, "proxy", None),
            "ra_active": ra_active,
            "ra_expires": ra_expires,
            "ra_opened": ra_opened,
            "ra_status": getattr(ra_info, "remote_assist_status", None),
        }
        if LooseVersion(RA_DURATION_API_VERSION) <= LooseVersion(api_version):
            default_info["remote_assist"]["ra_duration"] = getattr(
                ra_info, "remote_assist_duration", None
            )
    if LooseVersion(MAINTENANCE_API_VERSION) <= LooseVersion(api_version):
        default_info["maintenance_window"] = _maintenance_window_list(blade)
    if ra_info is not None and LooseVersion(EDGE_API_VERSION) <= LooseVersion(
        api_version
    ):
        # Pure1 Edge Services opt-ins, set by purefb_phonehome
        default_info["remote_assist"]["edge_management_enabled"] = getattr(
            ra_info, "edge_management_enabled", None
        )
        default_info["remote_assist"]["edge_agent_update_enabled"] = getattr(
            ra_info, "edge_agent_update_enabled", None
        )
    return default_info


# Performance samples (array, file system, bucket and client rows) share one
# metric layout; the protocol-specific endpoints each have their own.
PERF_FIELDS = (
    "bytes_per_op",
    "bytes_per_read",
    "bytes_per_write",
    "others_per_sec",
    "read_bytes_per_sec",
    "reads_per_sec",
    "time",
    "usec_per_other_op",
    "usec_per_read_op",
    "usec_per_write_op",
    "write_bytes_per_sec",
    "writes_per_sec",
)
NFS_OPS_FIELDS = (
    "accesses_per_sec",
    "aggregate_file_metadata_creates_per_sec",
    "aggregate_file_metadata_modifies_per_sec",
    "aggregate_file_metadata_reads_per_sec",
    "aggregate_other_per_sec",
    "aggregate_share_metadata_reads_per_sec",
    "aggregate_usec_per_file_metadata_create_op",
    "aggregate_usec_per_file_metadata_modify_op",
    "aggregate_usec_per_file_metadata_read_op",
    "aggregate_usec_per_other_op",
    "aggregate_usec_per_share_metadata_read_op",
    "creates_per_sec",
    "fsinfos_per_sec",
    "fsstats_per_sec",
    "getattrs_per_sec",
    "links_per_sec",
    "lookups_per_sec",
    "mkdirs_per_sec",
    "pathconfs_per_sec",
    "readdirpluses_per_sec",
    "readdirs_per_sec",
    "readlinks_per_sec",
    "reads_per_sec",
    "removes_per_sec",
    "renames_per_sec",
    "rmdirs_per_sec",
    "setattrs_per_sec",
    "symlinks_per_sec",
    "time",
    "usec_per_access_op",
    "usec_per_create_op",
    "usec_per_fsinfo_op",
    "usec_per_fsstat_op",
    "usec_per_getattr_op",
    "usec_per_link_op",
    "usec_per_lookup_op",
    "usec_per_mkdir_op",
    "usec_per_pathconf_op",
    "usec_per_read_op",
    "usec_per_readdir_op",
    "usec_per_readdirplus_op",
    "usec_per_readlink_op",
    "usec_per_remove_op",
    "usec_per_rename_op",
    "usec_per_rmdir_op",
    "usec_per_setattr_op",
    "usec_per_symlink_op",
    "usec_per_write_op",
    "writes_per_sec",
)
S3_OPS_FIELDS = (
    "others_per_sec",
    "read_buckets_per_sec",
    "read_objects_per_sec",
    "time",
    "usec_per_other_op",
    "usec_per_read_bucket_op",
    "usec_per_read_object_op",
    "usec_per_write_bucket_op",
    "usec_per_write_object_op",
    "write_buckets_per_sec",
    "write_objects_per_sec",
)
HTTP_OPS_FIELDS = (
    "others_per_sec",
    "read_dirs_per_sec",
    "read_files_per_sec",
    "time",
    "usec_per_other_op",
    "usec_per_read_dir_op",
    "usec_per_read_file_op",
    "usec_per_write_dir_op",
    "usec_per_write_file_op",
    "write_dirs_per_sec",
    "write_files_per_sec",
)
REPL_PERF_FIELDS = ("received_bytes_per_sec", "transmitted_bytes_per_sec")
OBJECT_BACKLOG_FIELDS = (
    "bytes_count",
    "delete_ops_count",
    "other_ops_count",
    "put_ops_count",
)
# The array samples clients for several seconds per request and lists S3
# clients per connection, so the listings are capped like the CLI does.
CLIENTS_PERF_LIMIT = 100


def _perf_fields(sample, fields):
    """Return the requested metric fields of a performance sample as a dict.

    Fields the array did not report come back as None; a missing sample
    gives an empty dict so callers can store the result as-is.
    """
    if sample is None:
        return {}
    return {field: getattr(sample, field, None) for field in fields}


def _perf_items(response):
    """Return the items of a successful list response, or an empty list."""
    if getattr(response, "status_code", None) != 200:
        return []
    return list(response.items)


def _perf_first(response):
    """Return the first item of a successful list response, or None."""
    items = _perf_items(response)
    return items[0] if items else None


def _performance_rows(read, listing):
    """Performance rows of every file system or every bucket

    The array reports the performance of at most ten file systems, or ten
    buckets, in one query. A query that names none is tried first; when
    the array answers that it covers too many, ``listing`` gives the names
    and the rows are read for ten of them at a time. The query that names
    none leaves out what is destroyed, so do the names. A file system or
    bucket removed since it was listed is skipped, and a failed read gives
    no rows. Without the names there are no rows either: when the array
    fails their listing, ``read`` is noted as failed with that answer.
    """
    res = read()
    if not _query_too_wide(res):
        return _perf_items(res)
    listed = listing()
    note_failed = getattr(read, "note_failed", None)
    if _read_failed(listed) and not _read_refused(listed) and callable(note_failed):
        note_failed(listed)
    names = [
        item.name
        for item in _perf_items(listed)
        if not getattr(item, "destroyed", False)
    ]
    return _listing_in_tens(read, "names", names, strict=False)


def _replication_perf(sample):
    """Flatten a ResourcePerformanceReplication sample.

    ``aggregate`` and ``periodic`` carry bytes received/transmitted per
    second; ``continuous`` adds the object replication backlog. The array
    omits sub-objects it has no data for, so every level is optional.
    """
    if sample is None:
        return {}
    continuous = getattr(sample, "continuous", None)
    repl_info = {
        "aggregate": _perf_fields(getattr(sample, "aggregate", None), REPL_PERF_FIELDS),
        "periodic": _perf_fields(getattr(sample, "periodic", None), REPL_PERF_FIELDS),
        "continuous": _perf_fields(continuous, REPL_PERF_FIELDS),
        "time": getattr(sample, "time", None),
    }
    if continuous is not None:
        repl_info["continuous"]["object_backlog"] = _perf_fields(
            getattr(continuous, "object_backlog", None), OBJECT_BACKLOG_FIELDS
        )
    return repl_info


def generate_perf_breakdown_dict(blade):
    """Protocol, replication and per-object performance for the performance subset.

    Every endpoint used here exists since REST 2.0, so there is no version
    gate. A failed GET leaves its key empty instead of failing the gather.
    The per-object samples are read for ten file systems or buckets at a
    time on an array that holds more than one query may cover.
    """
    breakdown = {
        "smb": _perf_fields(
            _perf_first(blade.get_arrays_performance(protocol="smb")), PERF_FIELDS
        ),
        "nfs_ops": _perf_fields(
            _perf_first(blade.get_arrays_nfs_specific_performance()), NFS_OPS_FIELDS
        ),
        "s3_ops": _perf_fields(
            _perf_first(blade.get_arrays_s3_specific_performance()), S3_OPS_FIELDS
        ),
        "http_ops": _perf_fields(
            _perf_first(blade.get_arrays_http_specific_performance()),
            HTTP_OPS_FIELDS,
        ),
        "replication": _replication_perf(
            _perf_first(blade.get_arrays_performance_replication())
        ),
        "filesystems": {},
        "buckets": {},
    }
    breakdown["replication"]["array_connections"] = {}
    breakdown["replication"]["targets"] = {}
    for conn in _perf_items(blade.get_array_connections_performance_replication()):
        remote = getattr(getattr(conn, "remote", None), "name", None) or getattr(
            conn, "id", None
        )
        if remote:
            breakdown["replication"]["array_connections"][remote] = _replication_perf(
                conn
            )
    for target in _perf_items(blade.get_targets_performance_replication()):
        breakdown["replication"]["targets"][target.name] = _replication_perf(target)
    for fsys in _performance_rows(
        blade.get_file_systems_performance, blade.get_file_systems
    ):
        breakdown["filesystems"][fsys.name] = _perf_fields(fsys, PERF_FIELDS)
    for bucket in _performance_rows(blade.get_buckets_performance, blade.get_buckets):
        breakdown["buckets"][bucket.name] = _perf_fields(bucket, PERF_FIELDS)
    for bucket in _performance_rows(
        blade.get_buckets_s3_specific_performance, blade.get_buckets
    ):
        breakdown["buckets"].setdefault(bucket.name, {})["s3"] = _perf_fields(
            bucket, S3_OPS_FIELDS
        )
    return breakdown


def generate_clients_dict(blade, api_version):
    """Per-client performance for the opt-in clients subset.

    Clients are reported as IP:PORT and each listing is capped at
    CLIENTS_PERF_LIMIT entries. The protocol selector and the S3-specific
    listing need REST 2.18; older arrays get the S3 keys back empty.
    """
    clients_info = {"nfs": {}, "s3": {}, "s3_ops": {}}
    for client in _perf_items(
        blade.get_arrays_clients_performance(limit=CLIENTS_PERF_LIMIT)
    ):
        clients_info["nfs"][client.name] = _perf_fields(client, PERF_FIELDS)
    if LooseVersion(CLIENTS_S3_API_VERSION) <= LooseVersion(api_version):
        for client in _perf_items(
            blade.get_arrays_clients_performance(
                protocol="s3", limit=CLIENTS_PERF_LIMIT
            )
        ):
            clients_info["s3"][client.name] = _perf_fields(client, PERF_FIELDS)
        for client in _perf_items(
            blade.get_arrays_clients_s3_specific_performance(limit=CLIENTS_PERF_LIMIT)
        ):
            clients_info["s3_ops"][client.name] = _perf_fields(client, S3_OPS_FIELDS)
    return clients_info


# Metrics of the array-wide rows of the performance subset
ARRAY_PERF_FIELDS = (
    "bytes_per_op",
    "bytes_per_read",
    "bytes_per_write",
    "read_bytes_per_sec",
    "reads_per_sec",
    "usec_per_other_op",
    "usec_per_read_op",
    "usec_per_write_op",
    "write_bytes_per_sec",
    "writes_per_sec",
)


def generate_perf_dict(blade):
    perf_info = {}
    # array-wide performance is refused to an identity scoped to a realm;
    # the rows it cannot read come back empty
    total_perf = _first_item(blade.get_arrays_performance())
    http_perf = _first_item(blade.get_arrays_performance(protocol="http"))
    s3_perf = _first_item(blade.get_arrays_performance(protocol="s3"))
    nfs_perf = _first_item(blade.get_arrays_performance(protocol="nfs"))
    perf_info["aggregate"] = _perf_fields(total_perf, ARRAY_PERF_FIELDS)
    perf_info["http"] = _perf_fields(http_perf, ARRAY_PERF_FIELDS)
    perf_info["s3"] = _perf_fields(s3_perf, ARRAY_PERF_FIELDS)
    perf_info["nfs"] = _perf_fields(nfs_perf, ARRAY_PERF_FIELDS)
    if (
        blade.get_array_connections_performance_replication().total_item_count or 0
    ) > 0:
        # a sample the array does not give, or gives without its periodic
        # part, reports null figures
        file_repl_perf = getattr(
            _first_item(
                blade.get_array_connections_performance_replication(type="file-system")
            ),
            "periodic",
            None,
        )
        obj_repl_perf = getattr(
            _first_item(
                blade.get_array_connections_performance_replication(type="object-store")
            ),
            "periodic",
            None,
        )
        perf_info["file_replication"] = {
            "received_bytes_per_sec": getattr(
                file_repl_perf, "received_bytes_per_sec", None
            ),
            "transmitted_bytes_per_sec": getattr(
                file_repl_perf, "transmitted_bytes_per_sec", None
            ),
        }
        perf_info["object_replication"] = {
            "received_bytes_per_sec": getattr(
                obj_repl_perf, "received_bytes_per_sec", None
            ),
            "transmitted_bytes_per_sec": getattr(
                obj_repl_perf, "transmitted_bytes_per_sec", None
            ),
        }
    perf_info.update(generate_perf_breakdown_dict(blade))
    return perf_info


def generate_quota_settings_dict(blade):
    """Legacy user and group quota notification settings (/quotas/settings).

    Keyed by the settings object name (a single object named management).
    The array omits contact from the response while it is unset.
    """
    quota_settings = {}
    res = blade.get_quotas_settings()
    if res.status_code != 200:
        return quota_settings
    for settings in list(res.items):
        quota_settings[settings.name] = {
            "contact": getattr(settings, "contact", None),
            "direct_notifications_enabled": getattr(
                settings, "direct_notifications_enabled", None
            ),
        }
    return quota_settings


def _directory_service_dict(ds_service):
    """One directory service as the config subset reports it

    The directory service of a server holds fewer settings than the ones
    of the array; a setting the array did not report reads as null.
    """
    management = getattr(ds_service, "management", None)
    nfs = getattr(ds_service, "nfs", None)
    return {
        "base_dn": getattr(ds_service, "base_dn", None),
        "bind_user": getattr(ds_service, "bind_user", None),
        "ca_certificate": getattr(
            getattr(ds_service, "ca_certificate", None), "name", None
        ),
        "ca_certificate_group": getattr(
            getattr(ds_service, "ca_certificate_group", None), "name", None
        ),
        "enabled": getattr(ds_service, "enabled", None),
        "management": {
            "user_login_attribute": getattr(management, "user_login_attribute", None),
            "user_object_class": getattr(management, "user_object_class", None),
        },
        "nis_servers": getattr(nfs, "nis_servers", None),
        "nis_domains": getattr(nfs, "nis_domains", None),
        "services": getattr(ds_service, "services", None),
        "join_ou": getattr(getattr(ds_service, "smb", None), "join_ou", None),
        "uris": getattr(ds_service, "uris", None),
    }


def _saml2_idp_dict(provider):
    """One SAML2 identity provider as the config subset reports it"""
    idp = getattr(provider, "idp", None)
    service = getattr(provider, "sp", None)
    return {
        "enabled": getattr(provider, "enabled", None),
        "array_url": getattr(provider, "array_url", None),
        "name": getattr(provider, "name", None),
        "prn": getattr(provider, "prn", None),
        "services": getattr(provider, "services", None),
        "binding": getattr(provider, "binding", None),
        "trust_other_saml_sps_in_fleet": getattr(
            getattr(provider, "management", None),
            "trust_other_saml_sps_in_fleet",
            None,
        ),
        "idp": {
            "url": getattr(idp, "url", None),
            "entity_id": getattr(idp, "entity_id", None),
            "encrypt_enabled": getattr(idp, "encrypt_assertion_enabled", None),
            "sign_enabled": getattr(idp, "sign_request_enabled", None),
            "metadata_url": getattr(idp, "metadata_url", None),
            "metadata_url_ca_certificate": getattr(
                getattr(idp, "metadata_url_ca_certificate", None), "name", None
            ),
            "metadata_url_ca_certificate_group": getattr(
                getattr(idp, "metadata_url_ca_certificate_group", None),
                "name",
                None,
            ),
            "verification_certificate": getattr(
                getattr(idp, "verification_certificate", None), "name", None
            ),
        },
        "sp": {
            "entity_id": getattr(service, "entity_id", None),
            "assertion_consumer_url": getattr(service, "assertion_consumer_url", None),
            "metadata_url": getattr(service, "metadata_url", None),
            "decrypt_cred": getattr(
                getattr(service, "decryption_credential", None), "name", None
            ),
            "sign_cred": getattr(
                getattr(service, "signing_credential", None), "name", None
            ),
        },
    }


def generate_local_directory_services_dict(blade):
    """Local directory services with their users and groups

    Keyed by the name of the local directory service, ``realm::name`` for
    one in a realm. Its users and groups are keyed by their own name, which
    is unique inside one local directory service only, so every user, group
    and membership is attributed by the id of the service it belongs to.
    """
    services = {}
    names_by_id = {}
    for service in _served_items(
        blade.get_directory_services_local_directory_services(),
        "the local directory services",
    ):
        services[service.name] = {
            "domain": getattr(service, "domain", None),
            "realms": _realm_names(service),
            "server": _reference_name(service, "server"),
            "users": {},
            "groups": {},
        }
        if isinstance(getattr(service, "id", None), str):
            names_by_id[service.id] = service.name

    if not services:
        return services

    def owner(row):
        reference = getattr(row, "local_directory_service", None)
        return services.get(
            names_by_id.get(
                getattr(reference, "id", None), getattr(reference, "name", None)
            )
        )

    for user in _served_items(
        blade.get_directory_services_local_users(), "the local users"
    ):
        service = owner(user)
        if service is not None:
            service["users"][user.name] = {
                "uid": getattr(user, "uid", None),
                "sid": getattr(user, "sid", None),
                "enabled": getattr(user, "enabled", None),
                "built_in": getattr(user, "built_in", None),
                "email": getattr(user, "email", None),
                "primary_group": _reference_name(user, "primary_group"),
                "groups": [],
            }
    for group in _served_items(
        blade.get_directory_services_local_groups(), "the local groups"
    ):
        service = owner(group)
        if service is not None:
            service["groups"][group.name] = {
                "gid": getattr(group, "gid", None),
                "sid": getattr(group, "sid", None),
                "built_in": getattr(group, "built_in", None),
                "email": getattr(group, "email", None),
                "members": [],
            }
    for row in _served_items(
        blade.get_directory_services_local_groups_members(),
        "the members of the local groups",
    ):
        service = owner(row)
        if service is None:
            continue
        group_name = _reference_name(row, "group")
        member = getattr(row, "member", None)
        member_name = getattr(member, "name", None)
        member_type = getattr(member, "resource_type", None)
        if group_name in service["groups"]:
            service["groups"][group_name]["members"].append(
                {"name": member_name, "resource_type": member_type}
            )
        if (
            isinstance(member_type, str)
            and member_type.endswith("/users")
            and member_name in service["users"]
        ):
            service["users"][member_name]["groups"].append(group_name)
    return services


def generate_config_dict(blade):
    config_info = {}
    api_version = get_rest_api_version(blade)
    config_info["dns"] = {}
    dns_configs = list(blade.get_dns().items)
    for config in dns_configs:
        config_info["dns"][config.name] = {
            "nameservers": config.nameservers,
            "domain": config.domain,
            "services": getattr(config, "services", None),
            "ca_certificate": getattr(
                getattr(config, "ca_certificate", None), "name", None
            ),
            "ca_certificate_group": getattr(
                getattr(config, "ca_certificate_group", None), "name", None
            ),
            "realms": _realm_names(config),
        }
        if hasattr(config, "sources"):
            # sources is a list of references (at most one), not a reference
            sources = getattr(config, "sources", None)
            if isinstance(sources, list):
                source = getattr(sources[0], "name", None) if sources else None
            else:
                source = getattr(sources, "name", None)
            config_info["dns"][config.name]["source"] = source
    smtp_config = list(blade.get_smtp_servers().items)
    config_info["smtp"] = {}
    for config in smtp_config:
        config_info["smtp"][config.name] = {
            "relay_host": getattr(config, "relay_host", None),
            "sender_domain": getattr(config, "sender_domain", None),
            "encryption_mode": getattr(config, "encryption_mode", None),
        }
    config_info["quota_settings"] = generate_quota_settings_dict(blade)
    alert_config = list(blade.get_alert_watchers().items)
    config_info["alert_watchers"] = {}
    for config in alert_config:
        config_info["alert_watchers"][config.name] = {
            "enabled": config.enabled,
            "minimum_notification_severity": config.minimum_notification_severity,
        }
    # Every directory service under its full name: the ones of the array
    # and the ones of each server, a server in a realm included
    # (realm::server_nfs). The three of the array keep their own keys.
    config_info["directory_services"] = {}
    directory_services = list(blade.get_directory_services().items)
    for ds_service in directory_services:
        entry = _directory_service_dict(ds_service)
        config_info["directory_services"][ds_service.name] = entry
        if ds_service.name in {"management", "nfs", "smb"}:
            config_info[f"{ds_service.name}_directory_service"] = entry
    # Forward backwards compatability. The management directory service is
    # not visible to an identity scoped to a realm.
    if "management_directory_service" in config_info:
        config_info["array_management"] = config_info["management_directory_service"]

    config_info["directory_service_roles"] = generate_directory_service_roles_dict(
        blade, api_version
    )
    if LooseVersion(LOCAL_DS_API_VERSION) <= LooseVersion(api_version):
        config_info["local_directory_services"] = (
            generate_local_directory_services_dict(blade)
        )
    config_info["ntp"] = getattr(_first_item(blade.get_arrays()), "ntp_servers", None)
    certs = list(blade.get_certificates().items)
    config_info["ssl_certs"] = {}
    for cert in certs:
        cert_name = cert.name
        valid_from = time.strftime(
            "%a, %d %b %Y %H:%M:%S %Z",
            time.localtime(cert.valid_from / 1000),
        )
        valid_to = time.strftime(
            "%a, %d %b %Y %H:%M:%S %Z",
            time.localtime(cert.valid_to / 1000),
        )
        config_info["ssl_certs"][cert_name] = {
            "certificate": getattr(cert, "certificate", None),
            "certificate_type": getattr(cert, "certificate_type", None),
            "common_name": getattr(cert, "common_name", None),
            "country": getattr(cert, "country", None),
            "email": getattr(cert, "email", None),
            "intermediate_certificate": getattr(cert, "intermediate_certificate", None),
            "issued_by": getattr(cert, "issued_by", None),
            "issued_to": getattr(cert, "issued_to", None),
            "key_size": getattr(cert, "key_size", None),
            "locality": getattr(cert, "locality", None),
            "organization": getattr(cert, "organization", None),
            "organizational_unit": getattr(cert, "organizational_unit", None),
            "realms": _realm_names(cert),
            "state": getattr(cert, "state", None),
            "status": getattr(cert, "status", None),
            "subject_alternative_names": getattr(
                cert, "subject_alternative_names", None
            ),
            "valid_from": valid_from,
            "valid_to": valid_to,
        }
    crt_grps = list(blade.get_certificate_groups().items)
    config_info["certificate_groups"] = []
    for crt_grp in crt_grps:
        config_info["certificate_groups"].append(crt_grp.name)
    config_info["syslog_servers"] = {}
    syslog_servers = list(blade.get_syslog_servers().items)
    for server in syslog_servers:
        server_name = server.name
        config_info["syslog_servers"][server_name] = {
            "uri": server.uri,
            "services": getattr(server, "services", None),
        }
    config_info["syslog_settings"] = {}
    for settings in list(blade.get_syslog_servers_settings().items):
        config_info["syslog_settings"][settings.name] = {
            "ca_certificate": _reference_name(settings, "ca_certificate"),
            "ca_certificate_group": _reference_name(settings, "ca_certificate_group"),
        }
    snmp_agents = list(blade.get_snmp_agents().items)
    config_info["snmp_agents"] = {}
    for agent in snmp_agents:
        agent_name = agent.name
        config_info["snmp_agents"][agent_name] = {
            "version": agent.version,
            "engine_id": agent.engine_id,
        }
        if config_info["snmp_agents"][agent_name]["version"] == "v3":
            config_info["snmp_agents"][agent_name]["auth_protocol"] = getattr(
                agent.v3, "auth_protocol", None
            )
            config_info["snmp_agents"][agent_name]["privacy_protocol"] = getattr(
                agent.v3, "privacy_protocol", None
            )
            config_info["snmp_agents"][agent_name]["user"] = getattr(
                agent.v3, "user", None
            )
    config_info["snmp_managers"] = {}
    snmp_managers = list(blade.get_snmp_managers().items)
    for manager in snmp_managers:
        mgr_name = manager.name
        config_info["snmp_managers"][mgr_name] = {
            "version": manager.version,
            "host": manager.host,
            "notification": manager.notification,
        }
        if config_info["snmp_managers"][mgr_name]["version"] == "v3":
            config_info["snmp_managers"][mgr_name]["auth_protocol"] = getattr(
                manager.v3, "auth_protocol", None
            )
            config_info["snmp_managers"][mgr_name]["privacy_protocol"] = getattr(
                manager.v3, "privacy_protocol", None
            )
            config_info["snmp_managers"][mgr_name]["user"] = getattr(
                manager.v3, "user", None
            )
    if LooseVersion(KMIP_API_VERSION) <= LooseVersion(api_version):
        config_info["kmip"] = {}
        for kmip in list(blade.get_kmip().items):
            config_info["kmip"][kmip.name] = {
                "uris": getattr(kmip, "uris", None),
                "ca_certificate": getattr(
                    getattr(kmip, "ca_certificate", None), "name", None
                ),
                "ca_certificate_group": getattr(
                    getattr(kmip, "ca_certificate_group", None), "name", None
                ),
            }
    if LooseVersion(SMTP_ENCRYPT_API_VERSION) <= LooseVersion(api_version):
        # saml2sso holds the first provider the array lists; an array can
        # hold more than one, so saml2_idps reports each under its name
        config_info["saml2sso"] = {}
        config_info["saml2_idps"] = {}
        saml2 = list(blade.get_sso_saml2_idps().items)
        if saml2:
            config_info["saml2sso"] = _saml2_idp_dict(saml2[0])
        for provider in saml2:
            config_info["saml2_idps"][provider.name] = _saml2_idp_dict(provider)
    if LooseVersion(OIDC_API_VERSION) <= LooseVersion(api_version):
        config_info["oidc_idps"] = generate_oidc_idps_dict(blade)
    return config_info


def generate_oidc_idps_dict(blade):
    """OIDC identity providers keyed by name (an array may hold several)."""
    idps_info = {}
    for idp in list(blade.get_sso_oidc_idps().items):
        idp_cfg = getattr(idp, "idp", None)
        idps_info[idp.name] = {
            "enabled": getattr(idp, "enabled", None),
            "prn": getattr(idp, "prn", None),
            "services": list(getattr(idp, "services", None) or []),
            "provider_url": getattr(idp_cfg, "provider_url", None),
            "ca_certificate": getattr(
                getattr(idp_cfg, "provider_url_ca_certificate", None), "name", None
            ),
            "ca_certificate_group": getattr(
                getattr(idp_cfg, "provider_url_ca_certificate_group", None),
                "name",
                None,
            ),
        }
    return idps_info


def generate_subnet_dict(blade):
    sub_info = {}
    subnets = list(blade.get_subnets().items)
    for sub in subnets:
        sub_name = sub.name
        if sub.enabled:
            sub_info[sub_name] = {
                "gateway": sub.gateway,
                "mtu": sub.mtu,
                "vlan": sub.vlan,
                "prefix": sub.prefix,
                "services": sub.services,
            }
            # Subnets on an array in Layer 3 (BGP) mode have no LAG
            sub_info[sub_name]["lag"] = getattr(
                sub.link_aggregation_group, "name", None
            )
            sub_info[sub_name]["interfaces"] = []
            for iface in sub.interfaces or []:
                sub_info[sub_name]["interfaces"].append({"name": iface.name})
    return sub_info


def generate_lag_dict(blade):
    lag_info = {}
    res = blade.get_link_aggregation_groups()
    if res.status_code != 200:
        # An array in Layer 3 (BGP) mode has no link aggregation groups
        # and the endpoint returns an error rather than an empty list
        return lag_info
    for groupcnt in list(res.items):
        lag_name = groupcnt.name
        lag_info[lag_name] = {
            "lag_speed": groupcnt.lag_speed,
            "port_speed": groupcnt.port_speed,
            "mac_address": getattr(groupcnt, "mac_address", None),
            "status": groupcnt.status,
        }
        lag_info[lag_name]["ports"] = []
        for port in groupcnt.ports or []:
            lag_info[lag_name]["ports"].append({"name": port.name})
    return lag_info


def generate_admin_dict(blade):
    """Return the array's administrators

    ``role`` is set only when the admin holds exactly one management access
    policy that corresponds to a legacy role of the same name; it is null for
    an admin with no, several, or a custom policy, so it is read through
    getattr. The policy names are reported from REST 2.19, the account type
    (local user, remote user or service account) and the authorization model
    of a remote user from REST 2.24, where the array exposes them.
    """
    admin_info = {}
    api_version = get_rest_api_version(blade)
    report_policies = LooseVersion(MAP_API_VERSION) <= LooseVersion(api_version)
    report_type = LooseVersion(ADMIN_TYPE_API_VERSION) <= LooseVersion(api_version)
    admins = list(blade.get_admins().items)
    for admin in admins:
        admin_name = admin.name
        admin_info[admin_name] = {
            "public_key": getattr(admin, "public_key", None),
            "local": getattr(admin, "is_local", None),
            "role": getattr(getattr(admin, "role", None), "name", None),
            "locked": getattr(admin, "locked", None),
            "lockout_remaining": getattr(admin, "lockout_remaining", None),
        }
        if report_policies:
            admin_info[admin_name]["management_access_policies"] = _reference_names(
                getattr(admin, "management_access_policies", None)
            )
        if report_type:
            admin_info[admin_name]["admin_type"] = getattr(admin, "admin_type", None)
            admin_info[admin_name]["authorization_model"] = getattr(
                admin, "authorization_model", None
            )
        # an admin without a token has api_token null or an object whose
        # timestamps are null; both read as None
        token = getattr(admin, "api_token", None)
        for key, field in (
            ("token_expires", "expires_at"),
            ("token_created", "created_at"),
        ):
            stamp = getattr(token, field, None)
            admin_info[admin_name][key] = (
                datetime.fromtimestamp(stamp / 1000).strftime("%Y-%m-%d %H:%M:%S")
                if stamp
                else None
            )
    return admin_info


def generate_public_keys_dict(blade):
    """Return the array's public keys keyed by name, each with its uses"""
    keys_info = {}
    res = blade.get_public_keys()
    if res.status_code != 200:
        return keys_info
    uses = {}
    uses_res = blade.get_public_keys_uses()
    if uses_res.status_code == 200:
        for item in list(uses_res.items):
            ref = getattr(item, "use", None)
            uses.setdefault(item.name, []).append(
                {
                    "name": getattr(ref, "name", None),
                    "resource_type": getattr(ref, "resource_type", None),
                }
            )
    for key in list(res.items):
        keys_info[key.name] = {
            "algorithm": getattr(key, "algorithm", None),
            "key_size": getattr(key, "key_size", None),
            "public_key": getattr(key, "public_key", None),
            "uses": uses.get(key.name, []),
        }
    return keys_info


def generate_targets_dict(blade):
    targets_info = {}
    targets = list(blade.get_targets().items)
    for target in targets:
        target_name = target.name
        targets_info[target_name] = {
            "address": target.address,
            "status": target.status,
            "status_details": target.status_details,
            "ca_certificate_group": getattr(
                getattr(target, "ca_certificate_group", None), "name", None
            ),
        }
    return targets_info


def generate_remote_creds_dict(blade):
    remote_creds_info = {}
    remote_creds = list(blade.get_object_store_remote_credentials().items)
    for remote_cred in remote_creds:
        cred_name = remote_cred.name
        remote_creds_info[cred_name] = {
            "access_key": remote_cred.access_key_id,
            "remote_array": remote_cred.remote.name,
            "secret_access_key": remote_cred.secret_access_key,
            "realms": _credential_realms(remote_cred),
        }
    return remote_creds_info


def generate_file_repl_dict(blade):
    file_repl_info = {}
    file_links = list(blade.get_file_system_replica_links().items)
    for file_link in file_links:
        fs_name = file_link.local_file_system.name
        file_repl_info[fs_name] = {
            "direction": file_link.direction,
            # the array reports the link type from REST 2.17
            "link_type": getattr(file_link, "link_type", None),
            "lag": file_link.lag,
            "status": file_link.status,
            # the SDK model calls this status_details; the key is kept for
            # backwards compatibility
            "status_detail": getattr(file_link, "status_details", None),
            "remote_fs": file_link.remote.name
            + ":"
            + file_link.remote_file_system.name,
            "recovery_point": file_link.recovery_point,
        }
        file_repl_info[fs_name]["policies"] = []
        for policy_cnt in file_link.policies:
            file_repl_info[fs_name]["policies"].append(policy_cnt.display_name)
    return file_repl_info


def generate_bucket_repl_dict(blade):
    bucket_repl_info = {}
    bucket_links = list(blade.get_bucket_replica_links().items)
    for bucket_link in bucket_links:
        bucket_name = bucket_link.local_bucket.name
        bucket_repl_info[bucket_name] = {
            "direction": bucket_link.direction,
            "lag": bucket_link.lag,
            "paused": bucket_link.paused,
            "status": bucket_link.status,
            "status_details": bucket_link.status_details,
            "remote_bucket": bucket_link.remote_bucket.name,
            "remote_array": bucket_link.remote.name,
            "remote_credentials": bucket_link.remote_credentials.name,
            "recovery_point": bucket_link.recovery_point,
            "object_backlog": {
                "bytes_count": bucket_link.object_backlog.bytes_count,
                "delete_ops_count": bucket_link.object_backlog.delete_ops_count,
                "other_ops_count": bucket_link.object_backlog.other_ops_count,
                "put_ops_count": bucket_link.object_backlog.put_ops_count,
            },
            "cascading_enabled": bucket_link.cascading_enabled,
        }
    return bucket_repl_info


def generate_network_dict(blade):
    net_info = {}
    ports = list(blade.get_network_interfaces().items)
    for port in ports:
        int_name = port.name
        # attached_servers is a list of references on the API even though an
        # interface carries at most one server; the subnet comes back as a
        # plain dict on current SDKs and as a reference on older ones.
        attached = getattr(port, "attached_servers", None) or []
        if not isinstance(attached, list):
            attached = []
        attached_names = [getattr(srv, "name", None) for srv in attached]
        subnet = getattr(port, "subnet", None)
        if isinstance(subnet, dict):
            subnet_name = subnet.get("name")
        else:
            subnet_name = getattr(subnet, "name", None)
        # realms (REST 2.19) and rdma_enabled (REST 2.28) are absent from
        # the interface model on older arrays
        realms = getattr(port, "realms", None) or []
        if not isinstance(realms, list):
            realms = []
        realm_names = [
            (
                realm.get("name")
                if isinstance(realm, dict)
                else getattr(realm, "name", None)
            )
            for realm in realms
        ]
        net_info[int_name] = {
            "type": getattr(port, "type", None),
            "mtu": getattr(port, "mtu", None),
            "vlan": getattr(port, "vlan", None),
            "address": getattr(port, "address", None),
            "services": getattr(port, "services", None),
            "gateway": getattr(port, "gateway", None),
            "netmask": getattr(port, "netmask", None),
            "server": attached_names[0] if attached_names else None,
            "attached_servers": attached_names,
            "subnet": subnet_name,
            "enabled": port.enabled,
            "rdma_enabled": getattr(port, "rdma_enabled", None),
            "realms": realm_names,
        }
    return net_info


def _ref_name(reference):
    """Name of an SDK reference that may be an object, a plain dict or None."""
    if isinstance(reference, dict):
        return reference.get("name")
    return getattr(reference, "name", None)


def generate_network_connectors_dict(blade):
    """Physical network connectors keyed by connector name (REST 2.17+).

    An unpopulated connector is reported as the array describes it, with a
    connector type of "-" and zero speeds.
    """
    connectors_info = {}
    res = blade.get_network_interfaces_connectors()
    if res.status_code != 200:
        return connectors_info
    for connector in list(res.items):
        connectors_info[connector.name] = {
            "connector_type": getattr(connector, "connector_type", None),
            "lane_speed": getattr(connector, "lane_speed", None),
            "lanes_per_port": getattr(connector, "lanes_per_port", None),
            "port_count": getattr(connector, "port_count", None),
            "port_speed": getattr(connector, "port_speed", None),
            "transceiver_type": getattr(connector, "transceiver_type", None),
        }
    return connectors_info


def generate_network_connector_performance_dict(blade):
    """Latest performance sample of every connector and blade NIC (REST 2.17+).

    The rows include the blade network interfaces (CHx.FBn), which are not
    connectors, so the dictionary is keyed independently of the connectors
    dictionary. Only the items are read; the aggregate total row is not.
    """
    perf_info = {}
    res = blade.get_network_interfaces_connectors_performance()
    if res.status_code != 200:
        return perf_info
    for perf in list(res.items):
        perf_info[perf.name] = {
            "link_aggregation_group": _ref_name(
                getattr(perf, "link_aggregation_group", None)
            )
        }
        for field in CONNECTOR_PERFORMANCE_FIELDS:
            perf_info[perf.name][field] = getattr(perf, field, None)
    return perf_info


def generate_network_connector_settings_dict(blade):
    """RoCE congestion control settings of the connectors (REST 2.17+).

    The array answers 400 "Congestion control is not enabled." until RoCE
    congestion control has been set up, so an error response yields an
    empty dictionary rather than a failure.
    """
    settings_info = {}
    res = blade.get_network_interfaces_connectors_settings()
    if res.status_code != 200:
        return settings_info
    for setting in list(res.items):
        roce = getattr(setting, "roce", None)
        ecn = getattr(roce, "default_ecn", None)
        pfc = getattr(roce, "default_pfc", None)
        settings_info[getattr(setting, "name", None) or "default"] = {
            "roce": {
                "enabled": getattr(roce, "enabled", None),
                "network_congestion_mode": getattr(
                    roce, "network_congestion_mode", None
                ),
                "trust_mode": getattr(roce, "trust_mode", None),
                "default_ecn": {
                    "marking_probability": getattr(ecn, "marking_probability", None),
                    "max_ecn_marked_threshold": getattr(
                        ecn, "max_ecn_marked_threshold", None
                    ),
                    "min_ecn_marked_threshold": getattr(
                        ecn, "min_ecn_marked_threshold", None
                    ),
                },
                "default_pfc": {
                    "port_buffer": getattr(pfc, "port_buffer", None),
                    "xoff_threshold": getattr(pfc, "xoff_threshold", None),
                    "xon_threshold": getattr(pfc, "xon_threshold", None),
                },
            }
        }
    return settings_info


def generate_lldp_neighbors_dict(blade):
    """LLDP neighbours keyed by local port name (REST 2.20+).

    Neighbours hang off the physical ports (CHx.FMy.ETHz), never off the
    VIP names that key the network dictionary, so they are kept apart.
    The array returns one row per neighbour and a port can see more than
    one (for example through an unmanaged switch), so every port maps to
    the list of its neighbours in the order the array reports them.
    """
    neighbors_info = {}
    res = blade.get_network_interfaces_neighbors()
    if res.status_code != 200:
        return neighbors_info
    for neighbor in list(res.items):
        chassis = getattr(neighbor, "neighbor_chassis", None)
        chassis_id = getattr(chassis, "id", None)
        port = getattr(neighbor, "neighbor_port", None)
        port_id = getattr(port, "id", None)
        capabilities = {}
        for capability in NEIGHBOR_CAPABILITIES:
            value = getattr(chassis, capability, None)
            capabilities[capability] = {
                "supported": getattr(value, "supported", None),
                "enabled": getattr(value, "enabled", None),
            }
        local_port = _ref_name(getattr(neighbor, "local_port", None))
        neighbors_info.setdefault(local_port, []).append(
            {
                "initial_ttl_in_sec": getattr(neighbor, "initial_ttl_in_sec", None),
                "neighbor_chassis": {
                    "id": {
                        "type": getattr(chassis_id, "type", None),
                        "value": getattr(chassis_id, "value", None),
                    },
                    "name": getattr(chassis, "name", None),
                    "description": getattr(chassis, "description", None),
                    "addresses": getattr(chassis, "addresses", None) or [],
                    "capabilities": capabilities,
                },
                "neighbor_port": {
                    "id": {
                        "type": getattr(port_id, "type", None),
                        "value": getattr(port_id, "value", None),
                    },
                    "description": getattr(port, "description", None),
                },
            }
        )
    return neighbors_info


def generate_connections_list(blade):
    """Current TCP connections of the array (REST 2.18+).

    The table changes with every call and is unbounded on a busy array,
    which is why the connections subset is not part of all.
    """
    connections = []
    res = blade.get_network_interfaces_network_connection_statistics()
    if res.status_code != 200:
        return connections
    for conn in list(res.items):
        local = getattr(conn, "local", None)
        remote = getattr(conn, "remote", None)
        connections.append(
            {
                "state": getattr(conn, "current_state", None),
                "local_address": getattr(local, "address", None),
                "local_port": getattr(local, "port", None),
                "remote_address": getattr(remote, "address", None),
                "remote_port": getattr(remote, "port", None),
                "time": getattr(conn, "time", None),
            }
        )
    return connections


# Space figures every REST version reports
SPACE_BASE_FIELDS = (
    "data_reduction",
    "snapshots",
    "total_physical",
    "unique",
    "virtual",
)
# Space figures reported from SPACE_API_VERSION
SPACE_EXTENDED_FIELDS = (
    "available_provisioned",
    "available_ratio",
    "destroyed",
    "destroyed_virtual",
)
# Key of each space figure in a file system entry, the names the bucket
# entries use
SPACE_ENTRY_KEYS = {
    "data_reduction": "data_reduction",
    "snapshots": "snapshot_space",
    "total_physical": "total_physical_space",
    "unique": "unique_space",
    "virtual": "virtual_space",
    "total_provisioned": "total_provisioned_space",
    "available_provisioned": "available_provisioned_space",
    "available_ratio": "available_ratio",
    "destroyed": "destroyed_space",
    "destroyed_virtual": "destroyed_virtual_space",
    "shared": "shared_space",
    "total_used": "total_used_space",
}
# Keys of a capacity subset block on every REST version
CAPACITY_SPACE_KEYS = (
    SPACE_BASE_FIELDS + ("total_provisioned",) + SPACE_EXTENDED_FIELDS + ("shared",)
)


def _space_figure(space, field):
    """Return one figure of a space object, None when the array sent none

    The SDK models the space of an object store account as a plain
    dictionary on REST 2.8 to 2.10 and as an object everywhere else.
    """
    if isinstance(space, dict):
        return space.get(field)
    return getattr(space, field, None)


def _space_figures(space, api_version, provisioned_version=SPACE_API_VERSION):
    """Return the space figures the REST version of the array reports

    The result is keyed by the REST field names. A figure the REST version
    does not have is left out; one the array did not send is None.
    ``provisioned_version`` is the REST version from which the object type
    reports total_provisioned.
    """
    version = LooseVersion(api_version)
    fields = list(SPACE_BASE_FIELDS)
    if LooseVersion(provisioned_version) <= version:
        fields.append("total_provisioned")
    if LooseVersion(SPACE_API_VERSION) <= version:
        fields.extend(SPACE_EXTENDED_FIELDS)
    if LooseVersion(SPACE_SHARED_API_VERSION) <= version:
        fields.append("shared")
    if LooseVersion(SPACE_TOTAL_USED_API_VERSION) <= version:
        fields.append("total_used")
    return {field: _space_figure(space, field) for field in fields}


def _capacity_space(space, api_version):
    """Return one block of the capacity subset from its own array space read

    The CAPACITY_SPACE_KEYS are returned on every REST version, null when
    the version does not report them; total_used is only returned by an
    array that has it.
    """
    figures = _space_figures(space, api_version)
    block = {key: figures.get(key) for key in CAPACITY_SPACE_KEYS}
    if "total_used" in figures:
        block["total_used"] = figures["total_used"]
    return block


def generate_capacity_dict(blade, api_version):
    capacity_info = {}
    total_cap = _first_item(blade.get_arrays_space())
    file_cap = _first_item(blade.get_arrays_space(type="file-system"))
    object_cap = _first_item(blade.get_arrays_space(type="object-store"))
    if total_cap is None or file_cap is None or object_cap is None:
        # array space is refused to an identity scoped to a realm; a read
        # of it that the array fails is named in the warning of the run
        return capacity_info
    capacity_info["total"] = getattr(total_cap, "capacity", None)
    # each block reports the figures of its own read, null for a record
    # the array gives without its space
    capacity_info["aggregate"] = _capacity_space(
        getattr(total_cap, "space", None), api_version
    )
    capacity_info["file-system"] = _capacity_space(
        getattr(file_cap, "space", None), api_version
    )
    capacity_info["object-store"] = _capacity_space(
        getattr(object_cap, "space", None), api_version
    )

    return capacity_info


def generate_snap_dict(blade):
    snap_info = {}
    snaps = list(blade.get_file_system_snapshots().items)
    api_version = get_rest_api_version(blade)
    for snap in snaps:
        snapshot = snap.name
        snap_info[snapshot] = {
            "destroyed": snap.destroyed,
            "source": snap.source.location.name,
            "suffix": snap.suffix,
            "created": datetime.fromtimestamp(
                snap.created / 1000,
                tz=timezone.utc,
            ).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "time_remaining": getattr(snap, "time_remaining", None),
            "policy": getattr(getattr(snap, "policy", None), "name", None),
            "owner": snap.owner.name,
            "owner_destroyed": snap.owner_destroyed,
            "source_display_name": snap.source.display_name,
            "source_is_local": snap.source.is_local,
            "source_location": snap.source.location.name,
            "policies": [],
        }
        if LooseVersion(PUBLIC_API_VERSION) <= LooseVersion(api_version):
            if hasattr(snap, "policies"):
                for policy in snap.policies:
                    snap_info[snapshot]["policies"].append(
                        {
                            "name": policy.name,
                            "location": policy.location.name,
                        }
                    )
    return snap_info


def _transfer_key(transfer, position):
    """Key of a snapshot transfer record: the name of its snapshot.

    The array keeps the transfer records of an eradicated snapshot and
    returns them without a name. Such a record is keyed by its own id, which
    every record carries and no other record shares, so each record keeps
    its entry and no key is null. A record that carries neither is keyed by
    its position in the answer.
    """
    return (
        getattr(transfer, "name", None)
        or getattr(transfer, "id", None)
        or "transfer-{0}".format(position)
    )


def generate_snap_transfer_dict(blade):
    """Transfer status of file system snapshots, keyed by snapshot name.

    The record of an eradicated snapshot has no name and is keyed by its id.
    """
    snap_transfer_info = {}
    snap_transfers = list(blade.get_file_system_snapshots_transfer().items)
    for position, snap_transfer in enumerate(snap_transfers, 1):
        transfer = _transfer_key(snap_transfer, position)
        snap_transfer_info[transfer] = {
            "completed": snap_transfer.completed,
            "data_transferred": snap_transfer.data_transferred,
            "progress": snap_transfer.progress,
            "direction": snap_transfer.direction,
            "remote": snap_transfer.remote.name,
            "remote_snapshot": snap_transfer.remote_snapshot.name,
            "started": snap_transfer.started,
            "status": snap_transfer.status,
        }
    return snap_transfer_info


def generate_fs_repl_transfer_dict(blade):
    """Transfer status of file system replica links.

    Keyed by snapshot name and then by remote array, so a snapshot that
    replicates to several arrays (fan-out) keeps one entry per transfer.
    The record of an eradicated snapshot has no name: it is keyed by its id,
    see _transfer_key(), and then by the name of its remote or, as the array
    returns such a record without that name, by the id of its remote.
    """
    fs_transfer_info = {}
    res = blade.get_file_system_replica_links_transfer()
    if res.status_code != 200:
        return fs_transfer_info
    for position, transfer in enumerate(list(res.items), 1):
        remote = getattr(getattr(transfer, "remote", None), "name", None)
        key = _transfer_key(transfer, position)
        remote_key = remote
        if not transfer.name:
            remote_id = getattr(getattr(transfer, "remote", None), "id", None)
            remote_key = remote or remote_id or key
        fs_transfer_info.setdefault(key, {})[remote_key] = {
            "completed": transfer.completed,
            "data_transferred": transfer.data_transferred,
            "progress": transfer.progress,
            "direction": transfer.direction,
            "local_snapshot": getattr(
                getattr(transfer, "local_snapshot", None), "name", None
            ),
            "remote": remote,
            "remote_snapshot": getattr(
                getattr(transfer, "remote_snapshot", None), "name", None
            ),
            "started": transfer.started,
            "status": transfer.status,
        }
    return fs_transfer_info


def _connection_paths_by_remote(blade):
    """Group the GET array-connections/path rows by remote array name.

    One connection has several paths (one per replication address and
    port). ``status_details`` is only meaningful when a path is not
    connected; the array returns it empty or omits it otherwise, so both
    shapes are normalised to None.
    """
    paths = {}
    for path in blade.get_array_connections_path().items:
        remote_name = getattr(getattr(path, "remote", None), "name", None)
        paths.setdefault(remote_name, []).append(
            {
                "source": getattr(path, "source", None),
                "destination": getattr(path, "destination", None),
                "status": getattr(path, "status", None),
                "status_details": getattr(path, "status_details", None) or None,
                "type": getattr(path, "type", None),
            }
        )
    return paths


def generate_array_conn_dict(blade):
    array_conn_info = {}
    arrays = list(blade.get_array_connections().items)
    for array in arrays:
        # Keep the connection object intact: rebinding `array` to the remote
        # name here made every attribute read below fail with AttributeError.
        remote_name = array.remote.name
        array_conn_info[remote_name] = {
            "encrypted": array.encrypted,
            "replication_addresses": array.replication_addresses,
            "management_address": array.management_address,
            "status": array.status,
            "version": array.version,
            "ca_certificate_group": getattr(
                getattr(array, "ca_certificate_group", None), "name", None
            ),
            "throttle": {
                "default_limit": _bytes_to_human(
                    getattr(array.throttle, "default_limit", None)
                ),
                "window_limit": _bytes_to_human(
                    getattr(array.throttle, "window_limit", None)
                ),
                "window_start": (
                    milliseconds_to_time(getattr(array.throttle.window, "start", None))
                    if getattr(array.throttle.window, "start", None)
                    else None
                ),
                "window_end": (
                    milliseconds_to_time(getattr(array.throttle.window, "end", None))
                    if getattr(array.throttle.window, "end", None)
                    else None
                ),
            },
        }
    # Per-path status of each connection (REST 2.0), the first thing to
    # check when replication or fleet management misbehaves.
    if array_conn_info:
        paths = _connection_paths_by_remote(blade)
        for remote_name in array_conn_info:
            array_conn_info[remote_name]["connection_paths"] = paths.get(
                remote_name, []
            )
    return array_conn_info


def generate_policies_dict(blade):
    policies_info = {}
    policies = list(blade.get_policies().items)
    for policy in policies:
        policy_name = policy.name
        policies_info[policy_name] = {
            "enabled": policy.enabled,
            "retention_lock": getattr(policy, "retention_lock", None),
            "policy_type": policy.policy_type,
            "realms": _realm_names(policy),
            "rules": {},
        }
        rules = getattr(policy, "rules", None)
        if rules:
            policies_info[policy_name]["rules"] = {
                "at": getattr(rules[0], "at", None),
                "every": getattr(rules[0], "every", None),
                "keep_for": getattr(rules[0], "keep_for", None),
                "time_zone": getattr(rules[0], "time_zone", None),
            }
    return policies_info


def _policy_member_rows(blade, policies):
    """Every row of GET policies-all/members

    One query returns the members of every policy, unless the array holds
    more object store users or roles than one query may cover; the members
    are then read for ten policies at a time.
    """
    res = blade.get_policies_all_members()
    if not _query_too_wide(res):
        return list(res.items)
    return _listing_in_tens(
        blade.get_policies_all_members,
        "policy_ids",
        [
            policy.id
            for policy in policies
            if isinstance(getattr(policy, "id", None), str)
        ],
    )


def _policy_members_by_name(blade, policies):
    """Map policy name -> members from GET policies-all/members.

    The endpoint covers every policy type (snapshot, access, telemetry,
    network, TLS ...) in a single response. Rows are attributed by policy
    id first, so a realm-scoped policy that shares its name with an
    array-level one keeps its own members. The server refuses responses
    over 150,000 rows, which an info read does not approach.
    """
    names_by_id = {policy.id: policy.name for policy in policies}
    members = {}
    for row in _policy_member_rows(blade, policies):
        policy_ref = getattr(row, "policy", None)
        policy_name = names_by_id.get(
            getattr(policy_ref, "id", None), getattr(policy_ref, "name", None)
        )
        member_ref = getattr(row, "member", None)
        member = {
            "name": getattr(member_ref, "name", None),
            "resource_type": getattr(member_ref, "resource_type", None),
        }
        if member["resource_type"] == "file-systems":
            # the array lists the file system of a WORM data policy in a
            # realm by its bare name
            member["name"] = _realm_qualified(member["name"], policy_name)
        if member["resource_type"] == "file-system-replica-links":
            link = getattr(row, "link", None)
            member["link"] = {
                "local_file_system": getattr(
                    getattr(link, "local_file_system", None), "name", None
                ),
                "remote": getattr(getattr(link, "remote", None), "name", None),
                "remote_file_system": getattr(
                    getattr(link, "remote_file_system", None), "name", None
                ),
            }
        members.setdefault(policy_name, []).append(member)
    return members


def generate_all_policies_dict(blade):
    policies_info = {}
    policies = list(blade.get_policies_all().items)
    for policy in policies:
        policy_name = policy.name
        policies_info[policy_name] = {
            "id": policy.id,
            "enabled": policy.enabled,
            "is_local": getattr(policy, "is_local", None),
            "location": getattr(getattr(policy, "location", None), "name", None),
            "policy_type": policy.policy_type,
            "realms": _policy_realms(policy),
        }
    if LooseVersion(POLICY_MEMBERS_API_VERSION) <= LooseVersion(
        get_rest_api_version(blade)
    ):
        members = _policy_members_by_name(blade, policies)
        for policy_name in policies_info:
            policies_info[policy_name]["members"] = members.get(policy_name, [])
    return policies_info


def generate_bucket_dict(blade, api_version):
    bucket_info = {}
    buckets = list(blade.get_buckets().items)
    for bucket in buckets:
        bucket_name = bucket.name
        space = _space_figures(
            getattr(bucket, "space", None), api_version, SPACE_PROVISIONED_API_VERSION
        )
        bucket_info[bucket_name] = {
            "versioning": bucket.versioning,
            "bucket_type": getattr(bucket, "bucket_type", None),
            "object_count": bucket.object_count,
            "id": bucket.id,
            "account_name": bucket.account.name,
            "data_reduction": space.get("data_reduction"),
            "snapshot_space": space.get("snapshots"),
            "total_physical_space": space.get("total_physical"),
            "unique_space": space.get("unique"),
            "virtual_space": space.get("virtual"),
            "total_provisioned_space": space.get("total_provisioned"),
            "available_provisioned_space": space.get("available_provisioned"),
            "available_ratio": space.get("available_ratio"),
            "destroyed_space": space.get("destroyed"),
            "destroyed_virtual_space": space.get("destroyed_virtual"),
            "created": bucket.created,
            "destroyed": bucket.destroyed,
            "time_remaining": getattr(bucket, "time_remaining", None),
            "time_remaining_status": getattr(bucket, "time_remaining_status", None),
            "retention_lock": bucket.retention_lock,
            "quota_limit": bucket.quota_limit,
            "object_lock_config": {
                "enabled": bucket.object_lock_config.enabled,
                "freeze_locked_objects": bucket.object_lock_config.freeze_locked_objects,
                "default_retention": getattr(
                    bucket.object_lock_config, "default_retention", None
                ),
                "default_retention_mode": getattr(
                    bucket.object_lock_config,
                    "default_retention_mode",
                    None,
                ),
            },
            "eradication_config": {
                "eradication_delay": getattr(
                    bucket.eradication_config, "eradication_delay", None
                ),
                "eradication_mode": getattr(
                    bucket.eradication_config, "eradication_mode", None
                ),
                "manual_eradication": bucket.eradication_config.manual_eradication,
            },
            "public_status": getattr(bucket, "public_status", None),
            "public_access_config": {
                "block_new_public_policies": getattr(
                    getattr(bucket, "public_access_config", None),
                    "block_new_public_policies",
                    None,
                ),
                "block_public_access": getattr(
                    getattr(bucket, "public_access_config", None),
                    "block_public_access",
                    None,
                ),
            },
            "lifecycle_rules": {},
        }
        # only an array whose REST version has these figures reports them
        if "shared" in space:
            bucket_info[bucket_name]["shared_space"] = space["shared"]
        if "total_used" in space:
            bucket_info[bucket_name]["total_used_space"] = space["total_used"]
        if not bucket.destroyed:
            all_rules = list(blade.get_lifecycle_rules(bucket_ids=[bucket.id]).items)
            for rule in all_rules:
                bucket_name = rule.bucket.name
                rule_id = rule.rule_id
                if rule.keep_previous_version_for:
                    keep_previous_version_for = int(
                        rule.keep_previous_version_for / 86400000
                    )
                else:
                    keep_previous_version_for = None
                if rule.keep_current_version_for:
                    keep_current_version_for = int(
                        rule.keep_current_version_for / 86400000
                    )
                else:
                    keep_current_version_for = None
                if rule.abort_incomplete_multipart_uploads_after:
                    abort_incomplete_multipart_uploads_after = int(
                        rule.abort_incomplete_multipart_uploads_after / 86400000
                    )
                else:
                    abort_incomplete_multipart_uploads_after = None
                if rule.keep_current_version_until:
                    keep_current_version_until = datetime.fromtimestamp(
                        rule.keep_current_version_until / 1000, tz=timezone.utc
                    ).strftime("%Y-%m-%d")
                else:
                    keep_current_version_until = None
                bucket_info[bucket_name]["lifecycle_rules"][rule_id] = {
                    "keep_previous_version_for (days)": keep_previous_version_for,
                    "keep_current_version_for (days)": keep_current_version_for,
                    "keep_current_version_until": keep_current_version_until,
                    "prefix": rule.prefix,
                    "enabled": rule.enabled,
                    "abort_incomplete_multipart_uploads_after (days)": abort_incomplete_multipart_uploads_after,
                    "cleanup_expired_object_delete_marker": rule.cleanup_expired_object_delete_marker,
                    "keep_previous_versions_count": getattr(
                        rule, "keep_previous_versions_count", None
                    ),
                    "tags": [
                        {"key": tag.key, "value": tag.value}
                        for tag in (getattr(rule, "tags", None) or [])
                    ],
                }

    return bucket_info


def generate_kerb_dict(blade):
    kerb_info = {}

    for keytab in blade.get_keytabs().items:
        prefix = keytab.prefix
        suffix = keytab.suffix

        if prefix not in kerb_info:
            kerb_info[prefix] = {}

        kerb_info[prefix][suffix] = {
            "fqdn": keytab.fqdn,
            "kvno": keytab.kvno,
            "principal": keytab.principal,
            "realm": keytab.realm,
            "encryption_type": keytab.encryption_type,
            "server": getattr(getattr(keytab, "server", None), "name", None),
            "source": getattr(getattr(keytab, "source", None), "name", None),
        }

    return kerb_info


def generate_ad_dict(blade):
    ad_info = {}

    active_directory = blade.get_active_directory()
    if active_directory.total_item_count == 0:
        return ad_info

    for ad in active_directory.items:
        ad_info[ad.name] = {
            "computer": ad.computer_name,
            "domain": ad.domain,
            "directory_servers": ad.directory_servers,
            "kerberos_servers": ad.kerberos_servers,
            "service_principals": ad.service_principal_names,
            "join_ou": ad.join_ou,
            "encryption_types": ad.encryption_types,
            "global_catalog_servers": getattr(ad, "global_catalog_servers", None),
            "server": getattr(getattr(ad, "server", None), "name", None),
            "ca_certificate": getattr(
                getattr(ad, "ca_certificate", None), "name", None
            ),
            "ca_certificate_group": getattr(
                getattr(ad, "ca_certificate_group", None), "name", None
            ),
            "realms": _realm_names(ad),
        }

    return ad_info


def generate_bucket_access_policies_dict(blade):
    policies_info = {}

    for bucket in blade.get_buckets().items:
        res = blade.get_buckets_bucket_access_policies(bucket_names=[bucket.name])

        if res.status_code == 200 and res.total_item_count != 0:
            for policy in res.items:
                policies_info[policy.name] = {
                    # BucketAccessPolicy has no description field, unlike the
                    # object store access policy reported further down.
                    "description": getattr(policy, "description", None),
                    "enabled": policy.enabled,
                    "local": policy.is_local,
                    "realms": _policy_realms(policy),
                    "rules": [],
                }

                for rule in policy.rules:
                    policies_info[policy.name]["rules"].append(
                        {
                            "actions": rule.actions,
                            "resources": rule.resources,
                            "all_principals": rule.principals.all,
                            "effect": rule.effect,
                            "name": rule.name,
                        }
                    )

    return policies_info


def generate_bucket_cross_object_policies_dict(blade):
    policies_info = {}

    for bucket in blade.get_buckets().items:
        res = blade.get_buckets_cross_origin_resource_sharing_policies(
            bucket_names=[bucket.name]
        )
        if res.status_code != 200:
            continue

        for policy in res.items:
            # The allowed_* lists live on the rules, not on the policy.
            policies_info[policy.name] = {
                "enabled": getattr(policy, "enabled", None),
                "local": getattr(policy, "is_local", None),
                "realms": _policy_realms(policy),
                "rules": [],
            }
            rules = blade.get_buckets_cross_origin_resource_sharing_policies_rules(
                policy_names=[policy.name]
            )
            if rules.status_code != 200:
                continue
            for rule in rules.items:
                policies_info[policy.name]["rules"].append(
                    {
                        "name": rule.name,
                        "allowed_headers": getattr(rule, "allowed_headers", None),
                        "allowed_methods": getattr(rule, "allowed_methods", None),
                        "allowed_origins": getattr(rule, "allowed_origins", None),
                    }
                )

    return policies_info


def generate_object_store_access_policies_dict(blade):
    policies_info = {}

    for policy in blade.get_object_store_access_policies().items:
        policy_name = policy.name
        policies_info[policy_name] = {
            "ARN": policy.arn,
            "description": policy.description,
            "enabled": policy.enabled,
            "local": policy.is_local,
            "realms": _policy_realms(policy),
            "rules": [],
        }

        for rule in policy.rules:
            policies_info[policy_name]["rules"].append(
                {
                    "actions": rule.actions,
                    "conditions": {
                        "source_ips": rule.conditions.source_ips,
                        "s3_delimiters": rule.conditions.s3_delimiters,
                        "s3_prefixes": rule.conditions.s3_prefixes,
                    },
                    "effect": rule.effect,
                    "name": rule.name,
                }
            )

    return policies_info


def generate_nfs_export_policies_dict(blade):
    policies_info = {}

    for policy in blade.get_nfs_export_policies().items:
        policy_name = policy.name
        policies_info[policy_name] = {
            "local": policy.is_local,
            "enabled": policy.enabled,
            "realms": _realm_names(policy),
            "rules": [],
        }

        for rule in policy.rules:
            policies_info[policy_name]["rules"].append(
                {
                    "access": rule.access,
                    "anongid": rule.anongid,
                    "anonuid": rule.anonuid,
                    "atime": rule.atime,
                    "client": rule.client,
                    "fileid_32bit": rule.fileid_32bit,
                    "permission": rule.permission,
                    "secure": rule.secure,
                    "security": rule.security,
                    "index": rule.index,
                }
            )

    return policies_info


def generate_smb_client_policies_dict(blade):
    policies_info = {}

    for policy in blade.get_smb_client_policies().items:
        policy_name = policy.name
        policies_info[policy_name] = {
            "local": policy.is_local,
            "enabled": policy.enabled,
            "version": policy.version,
            "realms": _realm_names(policy),
            "rules": [],
        }

        for rule in policy.rules:
            policies_info[policy_name]["rules"].append(
                {
                    "name": rule.name,
                    "change": getattr(rule, "change", None),
                    "full_control": getattr(rule, "full_control", None),
                    "principal": getattr(rule, "principal", None),
                    "read": getattr(rule, "read", None),
                    "client": getattr(rule, "client", None),
                    "index": getattr(rule, "index", None),
                    "policy_version": getattr(rule, "policy_version", None),
                    "encryption": getattr(rule, "encryption", None),
                    "permission": getattr(rule, "permission", None),
                }
            )

    return policies_info


def generate_smb_share_policies_dict(blade):
    policies_info = {}

    for policy in blade.get_smb_share_policies().items:
        policy_name = policy.name
        policies_info[policy_name] = {
            "local": getattr(policy, "is_local", None),
            "enabled": getattr(policy, "enabled", None),
            "realms": _realm_names(policy),
            "rules": [],
        }

        for rule in getattr(policy, "rules", None) or []:
            policies_info[policy_name]["rules"].append(
                {
                    "name": rule.name,
                    "principal": getattr(rule, "principal", None),
                    "change": getattr(rule, "change", None),
                    "full_control": getattr(rule, "full_control", None),
                    "read": getattr(rule, "read", None),
                }
            )

    return policies_info


def generate_network_access_policies_dict(blade):
    policies_info = {}

    for policy in blade.get_network_access_policies().items:
        policy_name = policy.name
        policies_info[policy_name] = {
            "local": getattr(policy, "is_local", None),
            "enabled": getattr(policy, "enabled", None),
            "version": getattr(policy, "version", None),
            "realms": _realm_names(policy),
            "rules": [],
        }

        for rule in getattr(policy, "rules", None) or []:
            policies_info[policy_name]["rules"].append(
                {
                    "name": rule.name,
                    "client": getattr(rule, "client", None),
                    "effect": getattr(rule, "effect", None),
                    "interfaces": getattr(rule, "interfaces", None),
                    "index": getattr(rule, "index", None),
                }
            )

    return policies_info


def generate_worm_data_policies_dict(blade):
    policies_info = {}
    # attachments are matched to their policy by its id
    names_by_id = {}
    api_version = get_rest_api_version(blade)
    has_autocommit = LooseVersion(WORM_AUTOCOMMIT_API_VERSION) <= LooseVersion(
        api_version
    )

    for policy in blade.get_worm_data_policies().items:
        policies_info[policy.name] = {
            "local": getattr(policy, "is_local", None),
            "enabled": getattr(policy, "enabled", None),
            "mode": getattr(policy, "mode", None),
            "retention_lock": getattr(policy, "retention_lock", None),
            "default_retention": getattr(policy, "default_retention", None),
            "min_retention": getattr(policy, "min_retention", None),
            "max_retention": getattr(policy, "max_retention", None),
            "realms": _realm_names(policy),
            "members": [],
        }
        if isinstance(getattr(policy, "id", None), str):
            names_by_id[policy.id] = policy.name
        if has_autocommit:
            # commit_mode and the autocommit configuration exist from REST
            # 2.29; delay_period is in milliseconds like the retentions.
            autocommit = getattr(policy, "autocommit_config", None)
            policies_info[policy.name]["commit_mode"] = getattr(
                policy, "commit_mode", None
            )
            policies_info[policy.name]["autocommit_config"] = {
                "delay_on": getattr(autocommit, "delay_on", None),
                "delay_period": getattr(autocommit, "delay_period", None),
            }

    for member in blade.get_worm_data_policies_members().items:
        policy_name = _policy_name_of(getattr(member, "policy", None), names_by_id)
        if policy_name in policies_info:
            # the array lists the file system of a policy in a realm by its
            # bare name; it is in the realm of the policy
            policies_info[policy_name]["members"].append(
                _realm_qualified(
                    getattr(getattr(member, "member", None), "name", None),
                    policy_name,
                )
            )

    return policies_info


def _subject_dict(subject):
    return {
        "id": getattr(subject, "id", None),
        "name": getattr(subject, "name", None),
        "sid": getattr(subject, "sid", None),
    }


def generate_quota_policies_dict(blade):
    """User-group quota policies with their rules and attached file systems.

    Requires REST API 2.25+ (QUOTA_POLICY_API_VERSION); callers gate on it.
    """
    policies_info = {}
    # rules and attachments are matched to their policy by its id
    names_by_id = {}

    for policy in blade.get_user_group_quota_policies().items:
        policies_info[policy.name] = {
            "local": getattr(policy, "is_local", None),
            "enabled": getattr(policy, "enabled", None),
            "location": getattr(getattr(policy, "location", None), "name", None),
            "realms": [
                getattr(realm, "name", None)
                for realm in (getattr(policy, "realms", None) or [])
            ],
            "rules": [],
            "members": [],
        }
        if isinstance(getattr(policy, "id", None), str):
            names_by_id[policy.id] = policy.name

    for rule in blade.get_user_group_quota_policies_rules().items:
        policy_name = _policy_name_of(getattr(rule, "policy", None), names_by_id)
        if policy_name in policies_info:
            policies_info[policy_name]["rules"].append(
                {
                    "name": rule.name,
                    "type": getattr(rule, "quota_type", None),
                    "subject": _subject_dict(getattr(rule, "subject", None)),
                    "quota_limit": getattr(rule, "quota_limit", None),
                    "enforced": getattr(rule, "enforced", None),
                    "notifications": getattr(rule, "notifications", None),
                    "index": getattr(rule, "index", None),
                }
            )

    for member in blade.get_user_group_quota_policies_members().items:
        policy_name = _policy_name_of(getattr(member, "policy", None), names_by_id)
        if policy_name in policies_info:
            # a policy in a realm is only attached to file systems of its
            # realm, which the array may list by their bare name
            policies_info[policy_name]["members"].append(
                _realm_qualified(
                    getattr(getattr(member, "member", None), "name", None),
                    policy_name,
                )
            )

    return policies_info


def _policy_quota_entry(item, subject_key):
    """One /file-systems/users or /file-systems/groups item as a dict."""
    limited_by = getattr(item, "limited_by", None)
    return {
        subject_key: _subject_dict(getattr(item, subject_key, None)),
        "quota_limit": getattr(item, "quota_limit", None),
        "usage": getattr(item, "usage", None),
        "percentage_used": getattr(item, "percentage_used", None),
        "limited_by": {
            "policy": getattr(getattr(limited_by, "policy", None), "name", None),
            "rule_name": getattr(limited_by, "rule_name", None),
        },
    }


def generate_tls_policies_dict(blade):
    policies_info = {}

    for policy in blade.get_tls_policies().items:
        policies_info[policy.name] = {
            "local": getattr(policy, "is_local", None),
            "enabled": getattr(policy, "enabled", None),
            "appliance_certificate": getattr(
                getattr(policy, "appliance_certificate", None), "name", None
            ),
            "min_tls_version": getattr(policy, "min_tls_version", None),
            "enabled_tls_ciphers": getattr(policy, "enabled_tls_ciphers", None),
            "disabled_tls_ciphers": getattr(policy, "disabled_tls_ciphers", None),
            "client_certificates_required": getattr(
                policy, "client_certificates_required", None
            ),
            "verify_client_certificate_trust": getattr(
                policy, "verify_client_certificate_trust", None
            ),
            "trusted_client_certificate_authority": getattr(
                getattr(policy, "trusted_client_certificate_authority", None),
                "name",
                None,
            ),
            "realms": _realm_names(policy),
            "network_interfaces": [],
        }

    for member in blade.get_tls_policies_network_interfaces().items:
        policy_name = getattr(getattr(member, "policy", None), "name", None)
        if policy_name in policies_info:
            policies_info[policy_name]["network_interfaces"].append(
                getattr(getattr(member, "member", None), "name", None)
            )

    # tls-policies/members also lists the policy applied to the array as a
    # whole (member resource_type "arrays"); interface members are above.
    for policy_name in policies_info:
        policies_info[policy_name]["array_wide"] = False
    for member in blade.get_tls_policies_members().items:
        policy_name = getattr(getattr(member, "policy", None), "name", None)
        member_type = getattr(getattr(member, "member", None), "resource_type", None)
        if member_type == "arrays" and policy_name in policies_info:
            policies_info[policy_name]["array_wide"] = True

    return policies_info


def generate_ssh_ca_policies_dict(blade):
    policies_info = {}
    signer_types = {"public-keys": "public_key", "certificates": "certificate"}

    for policy in blade.get_ssh_certificate_authority_policies().items:
        signer = getattr(policy, "signing_authority", None)
        signer_type = getattr(signer, "resource_type", None)
        policies_info[policy.name] = {
            "local": getattr(policy, "is_local", None),
            "enabled": getattr(policy, "enabled", None),
            "signing_authority": getattr(signer, "name", None),
            "signing_authority_type": signer_types.get(signer_type, signer_type),
            "static_authorized_principals": getattr(
                policy, "static_authorized_principals", None
            )
            or [],
            "realms": _realm_names(policy),
            "admins": [],
            "arrays": [],
        }

    for member in blade.get_ssh_certificate_authority_policies_members().items:
        policy_name = getattr(getattr(member, "policy", None), "name", None)
        if policy_name in policies_info:
            ref = getattr(member, "member", None)
            key = (
                "arrays"
                if getattr(ref, "resource_type", None) == "arrays"
                else "admins"
            )
            policies_info[policy_name][key].append(getattr(ref, "name", None))

    return policies_info


def generate_s3_export_policies_dict(blade):
    policies_info = {}

    for policy in blade.get_s3_export_policies().items:
        policy_name = policy.name
        policies_info[policy_name] = {
            "local": getattr(policy, "is_local", None),
            "enabled": getattr(policy, "enabled", None),
            "realms": _realm_names(policy),
            "rules": [],
        }

        for rule in getattr(policy, "rules", None) or []:
            policies_info[policy_name]["rules"].append(
                {
                    "name": rule.name,
                    "actions": getattr(rule, "actions", None),
                    "effect": getattr(rule, "effect", None),
                    "resources": getattr(rule, "resources", None),
                }
            )

    return policies_info


def generate_object_store_account_exports_dict(blade):
    exports_info = {}

    for export in blade.get_object_store_account_exports().items:
        exports_info[export.name] = {
            "enabled": getattr(export, "enabled", None),
            "account": getattr(getattr(export, "member", None), "name", None),
            "policy": getattr(getattr(export, "policy", None), "name", None),
            "server": getattr(getattr(export, "server", None), "name", None),
            "realms": _realm_names(export),
        }

    return exports_info


def generate_object_store_virtual_hosts_dict(blade):
    vhosts_info = {}

    for vhost in blade.get_object_store_virtual_hosts().items:
        attached = getattr(vhost, "attached_servers", None) or []
        if not isinstance(attached, list):
            attached = []
        vhosts_info[vhost.name] = {
            # Before REST 2.20 the name is the hostname
            "hostname": getattr(vhost, "hostname", None) or vhost.name,
            "attached_servers": [getattr(srv, "name", None) for srv in attached],
            "realms": _realm_names(vhost),
        }

    return vhosts_info


def generate_realms_dict(blade):
    realms_info = {}
    api_version = get_rest_api_version(blade)

    # Default object store server per realm (REST 2.20+). A realm without a
    # default has an empty object_store list or no defaults entry at all.
    default_servers = {}
    if LooseVersion(REALM_DEFAULTS_API_VERSION) <= LooseVersion(api_version):
        res = blade.get_realms_defaults()
        if res.status_code == 200:
            for defaults in res.items:
                realm_name = getattr(getattr(defaults, "realm", None), "name", None)
                object_store = getattr(defaults, "object_store", None) or []
                server = None
                if object_store:
                    server = getattr(
                        getattr(object_store[0], "server", None), "name", None
                    )
                default_servers[realm_name] = server

    # QoS policy each realm is a member of (REST 2.20+). An administrator
    # limited to a realm is shown no QoS policy.
    qos_policies = {}
    if LooseVersion(REALM_QOS_API_VERSION) <= LooseVersion(api_version):
        res = blade.get_qos_policies_members(member_types=["realms"])
        if res.status_code == 200:
            for membership in res.items:
                qos_policies.setdefault(
                    getattr(getattr(membership, "member", None), "name", None),
                    getattr(getattr(membership, "policy", None), "name", None),
                )

    for realm in blade.get_realms().items:
        space = getattr(realm, "space", None)
        created = getattr(realm, "created", None)
        realms_info[realm.name] = {
            "created": (
                datetime.fromtimestamp(created / 1000).strftime("%Y-%m-%d %H:%M:%S")
                if created
                else None
            ),
            "destroyed": getattr(realm, "destroyed", None),
            "time_remaining": getattr(realm, "time_remaining", None),
            "default_inbound_tls_policy": getattr(
                getattr(realm, "default_inbound_tls_policy", None), "name", None
            ),
            "default_object_server": default_servers.get(realm.name),
            "qos_policy": qos_policies.get(realm.name),
            "space": {
                "data_reduction": getattr(space, "data_reduction", None),
                "snapshots": getattr(space, "snapshots", None),
                "total_physical": getattr(space, "total_physical", None),
                "total_used": getattr(space, "total_used", None),
                "unique": getattr(space, "unique", None),
                "virtual": getattr(space, "virtual", None),
                "total_provisioned": getattr(space, "total_provisioned", None),
                "available_provisioned": getattr(space, "available_provisioned", None),
                "available_ratio": getattr(space, "available_ratio", None),
                "destroyed": getattr(space, "destroyed", None),
                "destroyed_virtual": getattr(space, "destroyed_virtual", None),
            },
        }

    return realms_info


def generate_resource_accesses_dict(blade):
    accesses_info = []

    for access in blade.get_resource_accesses().items:
        resource = getattr(access, "resource", None)
        scope = getattr(access, "scope", None)
        accesses_info.append(
            {
                "id": getattr(access, "id", None),
                "resource": getattr(resource, "name", None),
                "resource_type": getattr(resource, "resource_type", None),
                "scope": getattr(scope, "name", None),
                "scope_type": getattr(scope, "resource_type", None),
            }
        )

    return accesses_info


def generate_password_policies_dict(blade):
    policies_info = {}
    policies = list(blade.get_password_policies().items)
    for policy in policies:
        # Rules disabled on the array (set to 0) read back as absent and
        # are reported as null. Durations are reported in seconds, matching
        # the purefb_password_policy module and the admin settings values
        # in the default subset; the API stores milliseconds.
        lockout = getattr(policy, "lockout_duration", None)
        min_age = getattr(policy, "min_password_age", None)
        max_age = getattr(policy, "max_password_age", None)
        policies_info[policy.name] = {
            "enabled": getattr(policy, "enabled", None),
            "min_password_length": getattr(policy, "min_password_length", None),
            "max_login_attempts": getattr(policy, "max_login_attempts", None),
            "lockout_duration": (int(lockout / 1000) if lockout is not None else None),
            "password_history": getattr(policy, "password_history", None),
            "min_password_age": (int(min_age / 1000) if min_age is not None else None),
            "max_password_age": (int(max_age / 1000) if max_age is not None else None),
            "min_character_groups": getattr(policy, "min_character_groups", None),
            "min_characters_per_group": getattr(
                policy, "min_characters_per_group", None
            ),
            "enforce_username_check": getattr(policy, "enforce_username_check", None),
            "enforce_dictionary_check": getattr(
                policy, "enforce_dictionary_check", None
            ),
            "realms": _realm_names(policy),
        }
    return policies_info


def generate_object_store_accounts_dict(blade, api_version):
    account_info = {}

    for account in blade.get_object_store_accounts().items:
        acc_name = account.name
        space = _space_figures(
            getattr(account, "space", None),
            api_version,
            SPACE_PROVISIONED_API_VERSION,
        )

        account_info[acc_name] = {
            "object_count": account.object_count,
            "data_reduction": space.get("data_reduction"),
            "snapshots_space": space.get("snapshots"),
            "total_physical_space": space.get("total_physical"),
            "unique_space": space.get("unique"),
            "virtual_space": space.get("virtual"),
            "total_provisioned_space": space.get("total_provisioned"),
            "available_provisioned_space": space.get("available_provisioned"),
            "available_ratio": space.get("available_ratio"),
            "destroyed_space": space.get("destroyed"),
            "destroyed_virtual_space": space.get("destroyed_virtual"),
            "quota_limit": getattr(account, "quota_limit", None),
            "hard_limit_enabled": getattr(account, "hard_limit_enabled", None),
            "total_provisioned": space.get("total_provisioned"),
            "realms": _realm_names(account),
            "users": {},
            "bucket_defaults": {
                "hard_limit_enabled": getattr(
                    getattr(account, "bucket_defaults", None),
                    "hard_limit_enabled",
                    None,
                ),
                "quota_limit": getattr(
                    getattr(account, "bucket_defaults", None),
                    "quota_limit",
                    None,
                ),
            },
            "public_access_config": {
                "block_new_public_policies": getattr(
                    getattr(account, "public_access_config", None),
                    "block_new_public_policies",
                    None,
                ),
                "block_public_access": getattr(
                    getattr(account, "public_access_config", None),
                    "block_public_access",
                    None,
                ),
            },
        }
        # only an array whose REST version has these figures reports them
        if "shared" in space:
            account_info[acc_name]["shared_space"] = space["shared"]
        if "total_used" in space:
            account_info[acc_name]["total_used_space"] = space["total_used"]

        # Users for this account
        acc_users = blade.get_object_store_users(filter=f'name="{acc_name}/*"').items

        for acc_user in acc_users:
            user_name = acc_user.name.split("/")[1]
            account_info[acc_name]["users"][user_name] = {
                "keys": [],
                "policies": [],
            }

            # Access Keys
            keys_res = blade.get_object_store_access_keys(
                filter=f'user.name="{acc_user.name}"'
            )
            if keys_res.total_item_count != 0:
                for key in keys_res.items:
                    # The name of the key of a user in a realm carries the
                    # realm prefix; the access key ID never does. The array
                    # reports the ID from REST 2.20.
                    access_key_id = getattr(key, "access_key_id", None)
                    if not isinstance(access_key_id, str) or not access_key_id:
                        access_key_id = key.name.rpartition("::")[2]
                    account_info[acc_name]["users"][user_name]["keys"].append(
                        {
                            "name": key.name,
                            "enabled": bool(key.enabled),
                            "access_key_id": access_key_id,
                        }
                    )

            # Policies
            policies_res = blade.get_object_store_access_policies_object_store_users(
                member_names=[acc_user.name]
            )
            if policies_res.total_item_count != 0:
                for policy in policies_res.items:
                    account_info[acc_name]["users"][user_name]["policies"].append(
                        policy.policy.name
                    )

    return account_info


def generate_object_store_roles_dict(blade):
    roles_info = {}
    res = blade.get_object_store_roles()
    if res.status_code != 200:
        return roles_info
    for role in list(res.items):
        entities = getattr(role, "trusted_entities", None)
        if not isinstance(entities, list):
            entities = []
        roles_info[role.name] = {
            "account": getattr(getattr(role, "account", None), "name", None),
            "created": getattr(role, "created", None),
            "max_session_duration": getattr(role, "max_session_duration", None),
            "prn": getattr(role, "prn", None),
            "trusted_entities": [getattr(entity, "name", None) for entity in entities],
            "access_policies": [],
        }
    links = blade.get_object_store_roles_object_store_access_policies()
    rows = []
    if links.status_code == 200:
        rows = list(links.items)
    elif _query_too_wide(links):
        # the array lists the policies of at most ten roles in one query
        rows = _listing_in_tens(
            blade.get_object_store_roles_object_store_access_policies,
            "member_names",
            list(roles_info),
            strict=False,
        )
    for link in rows:
        role_name = getattr(getattr(link, "member", None), "name", None)
        if role_name in roles_info:
            roles_info[role_name]["access_policies"].append(link.policy.name)
    return roles_info


def generate_fs_dict(blade, exports=None, api_version=None, worm_policies=None):
    """Return the per-filesystem dict.

    ``exports`` is the array-wide File System Exports list (REST 2.16+),
    ``api_version`` enables the quota-policy view (REST 2.25+) and
    ``worm_policies`` maps a filesystem, by id or by name, to its WORM data
    policy (REST 2.15+, from generate_fs_worm_policies_dict). main() passes
    None for any
    of them when the array is too old and the matching keys are left out.
    """
    fs_info = {}
    # the quota-policy view needs REST 2.25; without an api_version it is skipped
    quota_view = api_version is not None and LooseVersion(
        QUOTA_POLICY_API_VERSION
    ) <= LooseVersion(api_version)
    attached_policies = {}
    if quota_view:
        # one listing of every attachment, looked up per file system below
        res = blade.get_file_systems_user_group_quota_policies()
        if res.status_code == 200:
            for attached in res.items:
                key = _attachment_key(getattr(attached, "member", None))
                if key:
                    attached_policies[key] = getattr(
                        getattr(attached, "policy", None), "name", None
                    )
    by_fs = {}
    # the storage class is reported whenever the array supports it, whether
    # or not the caller passed api_version for the quota-policy view
    array_api_version = get_rest_api_version(blade)
    for e in exports or []:
        by_fs.setdefault(e.get("filesystem"), []).append(e)
    for fsystem in blade.get_file_systems().items:
        share = fsystem.name

        nfs = getattr(fsystem, "nfs", None)
        smb = getattr(fsystem, "smb", None)
        multi = getattr(fsystem, "multi_protocol", None)
        # A filesystem copy reports its source filesystem here; a plain
        # filesystem has a source with no name.
        source = getattr(fsystem, "source", None)
        source_location = getattr(source, "location", None)

        fs_info[share] = {
            "fast_remove": fsystem.fast_remove_directory_enabled,
            "snapshot_enabled": fsystem.snapshot_directory_enabled,
            "provisioned": fsystem.provisioned,
            "destroyed": fsystem.destroyed,
            "realms": _realm_names(fsystem),
            "nfs_rules": getattr(nfs, "rules", None),
            "nfs_v3": getattr(nfs, "v3_enabled", False),
            "nfs_v4_1": getattr(nfs, "v4_1_enabled", False),
            "user_quotas": {},
            "group_quotas": {},
            "http": fsystem.http.enabled,
            "smb_mode": getattr(smb, "acl_mode", None),
            "multi_protocol": {
                # safegaurd_acls is kept for backwards compatibility
                "safegaurd_acls": getattr(multi, "safeguard_acls", None),
                "safeguard_acls": getattr(multi, "safeguard_acls", None),
                "access_control_style": getattr(multi, "access_control_style", None),
            },
            "hard_limit": fsystem.hard_limit_enabled,
            "promotion_status": fsystem.promotion_status,
            "requested_promotion_state": fsystem.requested_promotion_state,
            "writable": fsystem.writable,
            "source": {
                "is_local": getattr(source, "is_local", None),
                "name": getattr(source, "name", None),
                "resource_type": getattr(source, "resource_type", None),
                "display_name": getattr(source, "display_name", None),
                "location": getattr(source_location, "name", None),
            },
            "default_group_quota": fsystem.default_group_quota,
            "default_user_quota": fsystem.default_user_quota,
            "export_policy": getattr(getattr(nfs, "export_policy", None), "name", None),
            "smb_client_policy": getattr(
                getattr(smb, "client_policy", None), "name", None
            ),
            "smb_share_policy": getattr(
                getattr(smb, "share_policy", None), "name", None
            ),
            "smb_continuous_availability_enabled": getattr(
                smb, "continuous_availability_enabled", False
            ),
            "multi_protocol_access_control_style": getattr(
                multi, "access_control_style", None
            ),
            "multi_protocol_safeguard_acls": getattr(multi, "safeguard_acls", None),
        }
        # space figures under the names the bucket entries use; a figure the
        # REST version of the array does not have is left out
        space = _space_figures(getattr(fsystem, "space", None), array_api_version)
        for field, figure in space.items():
            fs_info[share][SPACE_ENTRY_KEYS[field]] = figure
        if LooseVersion(FS_STORAGE_CLASS_API_VERSION) <= LooseVersion(
            array_api_version
        ):
            # The array returns storage_class as an object; platforms without
            # storage classes return it with no name, so the name is null there.
            fs_info[share]["storage_class"] = getattr(
                getattr(fsystem, "storage_class", None), "name", None
            )
        if exports is not None:
            fs_info[share]["file_system_exports"] = by_fs.get(share, [])
        if worm_policies is not None:
            # eradication_config is on the filesystem from REST 2.15; the WORM
            # data policy only shows through GET file-systems/worm-data-policies
            fs_info[share]["eradication_mode"] = getattr(
                getattr(fsystem, "eradication_config", None),
                "eradication_mode",
                None,
            )
            fs_info[share]["worm_policy"] = _attached_policy(worm_policies, fsystem)

        if quota_view:
            # attached user-group quota policy and the usage it limits
            fs_info[share]["quota_policy"] = _attached_policy(
                attached_policies, fsystem
            )
            fs_info[share]["policy_quotas"] = {"users": [], "groups": []}
            res = blade.get_file_systems_users(file_system_names=[share])
            if res.status_code == 200:
                for user in res.items:
                    fs_info[share]["policy_quotas"]["users"].append(
                        _policy_quota_entry(user, "user")
                    )
            res = blade.get_file_systems_groups(file_system_names=[share])
            if res.status_code == 200:
                for group in res.items:
                    fs_info[share]["policy_quotas"]["groups"].append(
                        _policy_quota_entry(group, "group")
                    )

        # Group and user quotas. A file system eradicated since the listing
        # was taken has none left to read and is reported without them.
        for group_quota in _items_of_named(
            blade.get_quotas_groups(file_system_names=[share]),
            "the group quotas of file system {0}".format(share),
        ):
            group_name = group_quota.name.rsplit("/", 1)[1]
            fs_info[share]["group_quotas"][group_name] = {
                "group_id": getattr(group_quota.group, "id", None),
                "group_name": getattr(group_quota.group, "name", None),
                "quota": group_quota.quota,
                "usage": group_quota.usage,
            }

        for user_quota in _items_of_named(
            blade.get_quotas_users(file_system_names=[share]),
            "the user quotas of file system {0}".format(share),
        ):
            user_name = user_quota.name.rsplit("/", 1)[1]
            fs_info[share]["user_quotas"][user_name] = {
                "user_id": getattr(user_quota.user, "id", None),
                "user_name": getattr(user_quota.user, "name", None),
                "quota": user_quota.quota,
                "usage": user_quota.usage,
            }

    return fs_info


def generate_fs_worm_policies_dict(blade):
    """Map each filesystem to the WORM data policy attached to it.

    The array lists a filesystem in a realm by its bare name here, so the
    map is keyed by filesystem id, and by name only for a row without an
    id; _attached_policy() reads it. Requires REST API 2.15+
    (WORM_API_VERSION); callers gate on the version before invoking.
    Filesystems without a WORM data policy are absent.
    """
    worm_policies = {}
    for member in blade.get_file_systems_worm_data_policies().items:
        key = _attachment_key(getattr(member, "member", None))
        if key and key not in worm_policies:
            worm_policies[key] = getattr(getattr(member, "policy", None), "name", None)
    return worm_policies


def generate_drives_dict(blade):
    """
    Drives information is only available for the Legend chassis.
    The Legend chassis product_name has // in it so only bother if
    that is the case.
    """
    drives_info = {}
    # The product type of the array says whether it has drives to list. A
    # read of the array that fails gives none, and so does an array that
    # is reported without its product type: no drives are listed then. The
    # failed read is named in the warning of the run.
    res = blade.get_arrays()
    arrays = [] if _read_failed(res) else list(res.items or [])
    if not arrays:
        return drives_info

    product_type = getattr(arrays[0], "product_type", None) or ""

    if "//" not in product_type:
        return drives_info

    for drive in blade.get_drives().items:
        drives_info[drive.name] = {
            "progress": getattr(drive, "progress", None),
            "raw_capacity": getattr(drive, "raw_capacity", None),
            "status": getattr(drive, "status", None),
            "details": getattr(drive, "details", None),
            "type": getattr(drive, "type", None),
        }
    return drives_info


def generate_servers_dict(blade):
    servers_info = {}
    for server in blade.get_servers().items:
        servers_info[server.name] = {
            "created": datetime.fromtimestamp(server.created / 1000).strftime(
                "%Y-%m-%d %H:%M:%S"
            ),
            "dns": [dns.name for dns in server.dns],
            "directory_services": [ds.name for ds in server.directory_services],
            # local_directory_service arrived in REST 2.24 and realms in 2.19;
            # older arrays return servers without either field
            "local_directory_service": getattr(
                getattr(server, "local_directory_service", None), "name", None
            ),
            "realms": [realm.name for realm in (getattr(server, "realms", None) or [])],
        }
    return servers_info


def generate_file_system_exports_dict(blade):
    """Return the list of File System Exports for the whole array.

    Requires REST API 2.16+ (SERVERS_API_VERSION). Callers must gate on
    the API version before invoking; this helper does not check.
    """
    exports = []
    for exp in blade.get_file_system_exports().items:
        member = getattr(exp, "member", None)
        server = getattr(exp, "server", None)
        policy = getattr(exp, "policy", None)
        share_policy = getattr(exp, "share_policy", None)
        ptype = getattr(exp, "policy_type", None)
        exports.append(
            {
                "export_name": getattr(exp, "export_name", None),
                "type": ptype,
                "filesystem": getattr(member, "name", None),
                "server": getattr(server, "name", None),
                "export_policy": (
                    getattr(policy, "name", None) if ptype == "NFS" else None
                ),
                "client_policy": (
                    getattr(policy, "name", None) if ptype == "SMB" else None
                ),
                "share_policy": (
                    getattr(share_policy, "name", None) if ptype == "SMB" else None
                ),
            }
        )
    return exports


def generate_fs_junctions_dict(blade):
    junctions_info = {}
    res = blade.get_file_system_junctions()
    if res.status_code != 200:
        return junctions_info
    for junction in list(res.items):
        # The array reports both file systems by their bare name. They are
        # in the realm of the junction, whose own name carries the prefix.
        junctions_info[junction.name] = {
            "origin": _realm_qualified(
                getattr(getattr(junction, "origin_file_system", None), "name", None),
                junction.name,
            ),
            "destination": _realm_qualified(
                getattr(
                    getattr(junction, "destination_file_system", None), "name", None
                ),
                junction.name,
            ),
            "path": getattr(junction, "junction_origin_path", None),
            "status": getattr(junction, "status", None),
        }
    return junctions_info


def generate_legal_holds_dict(blade):
    """File legal holds keyed by name, each with the paths it is applied to.

    Requires REST API 2.17+ (LEGAL_HOLD_API_VERSION). Callers gate on it.
    """
    holds_info = {}
    for hold in blade.get_legal_holds().items:
        holds_info[hold.name] = {
            "description": getattr(hold, "description", None),
            "realms": [
                getattr(realm, "name", None)
                for realm in (getattr(hold, "realms", None) or [])
            ],
            "held_entities": [],
        }
    for entity in blade.get_legal_holds_held_entities().items:
        hold_name = getattr(getattr(entity, "legal_hold", None), "name", None)
        if hold_name in holds_info:
            holds_info[hold_name]["held_entities"].append(
                {
                    "file_system": getattr(
                        getattr(entity, "file_system", None), "name", None
                    ),
                    "path": getattr(entity, "path", None),
                    "status": getattr(entity, "status", None),
                }
            )
    return holds_info


def generate_telemetry_targets_dict(blade):
    targets_info = {}
    for target in list(blade.get_telemetry_targets().items):
        targets_info[target.name] = {
            "enabled": getattr(target, "enabled", None),
            "endpoint": getattr(target, "endpoint", None),
            "transport": getattr(target, "transport", None),
            "vendor": getattr(target, "vendor", None),
            "source": getattr(getattr(target, "source", None), "name", None),
            "ca_certificate": getattr(
                getattr(target, "ca_certificate", None), "name", None
            ),
            "ca_certificate_group": getattr(
                getattr(target, "ca_certificate_group", None), "name", None
            ),
            "client_certificate": getattr(
                getattr(target, "client_certificate", None), "name", None
            ),
            # The array only ever returns "***" for a configured token.
            "api_token_configured": bool(getattr(target, "api_token", None)),
            "resource_attributes": [
                {
                    "key": getattr(attr, "key", None),
                    "value": getattr(attr, "value", None),
                }
                for attr in (getattr(target, "resource_attributes", None) or [])
            ],
        }
    return targets_info


def generate_fleet_dict(blade):
    """Return the fleet the array belongs to, keyed by name, with its members

    An array that is not in a fleet answers both reads with no items, and
    credentials without fleet rights are refused; a refused read gives the
    same empty structure instead of an error (an error response carries no
    ``items`` at all).
    """
    fleet_info = {}
    res = blade.get_fleets()
    if res.status_code != 200:
        return fleet_info
    fleet_items = list(res.items)
    if not fleet_items:
        return fleet_info

    fleet_name = getattr(fleet_items[0], "name", None)
    if not fleet_name:
        return fleet_info
    fleet_info[fleet_name] = {"members": {}}
    res = blade.get_fleets_members()
    if res.status_code != 200:
        return fleet_info
    for member in list(res.items):
        fleet_info[fleet_name]["members"][member.member.name] = {
            "status": member.status,
            "status_details": member.status_details,
        }
    return fleet_info


def _ref_dict(reference):
    """Return the name and resource type of a reference"""
    return {
        "name": getattr(reference, "name", None),
        "resource_type": getattr(reference, "resource_type", None),
    }


def _epoch_to_string(stamp):
    """Format a millisecond UNIX timestamp the way the module does elsewhere"""
    if not stamp:
        return None
    return datetime.fromtimestamp(stamp / 1000).strftime("%Y-%m-%d %H:%M:%S")


def _to_plain(value):
    """Recursively convert SDK objects into JSON-safe primitives"""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, list):
        return [_to_plain(item) for item in value]
    if isinstance(value, dict):
        return {key: _to_plain(item) for key, item in value.items()}
    if hasattr(value, "__dict__"):
        return {
            key: _to_plain(item)
            for key, item in vars(value).items()
            if not key.startswith("_")
        }
    return str(value)


def _collate_by_name(items):
    """Key a list of named SDK objects by their name"""
    collated = {}
    for item in items or []:
        plain = _to_plain(item)
        name = plain.get("name") if isinstance(plain, dict) else None
        if name:
            collated[name] = plain
    return collated


def generate_admin_cache_dict(blade):
    """Return the cached remote administrators keyed by name

    The cache is reported as it stands; ``refresh`` is never passed because
    it makes the array look every entry up in the directory service again.
    ``role`` is null unless the entry holds exactly one management access
    policy named after a legacy role.
    """
    cache_info = {}
    res = blade.get_admins_cache()
    if res.status_code != 200:
        return cache_info
    for entry in list(res.items):
        cache_info[entry.name] = {
            "authorization_model": getattr(entry, "authorization_model", None),
            "management_access_policies": [
                _ref_name(policy)
                for policy in (getattr(entry, "management_access_policies", None) or [])
            ],
            "role": _ref_name(getattr(entry, "role", None)),
            "time": _epoch_to_string(getattr(entry, "time", None)),
        }
    return cache_info


def generate_management_access_policies_dict(blade):
    """Return the management access policies with their rules and members

    Rules are reported in evaluation order. Members are the administrators
    and directory service role mappings the policy applies to.
    """
    policies_info = {}
    res = blade.get_management_access_policies()
    if res.status_code != 200:
        return policies_info
    for policy in list(res.items):
        policies_info[policy.name] = {
            "enabled": getattr(policy, "enabled", None),
            "is_local": getattr(policy, "is_local", None),
            "location": _ref_name(getattr(policy, "location", None)),
            "aggregation_strategy": getattr(policy, "aggregation_strategy", None),
            "realms": [
                _ref_name(realm) for realm in (getattr(policy, "realms", None) or [])
            ],
            "rules": [
                {
                    "name": getattr(rule, "name", None),
                    "index": getattr(rule, "index", None),
                    "role": _ref_name(getattr(rule, "role", None)),
                    "scope": _ref_name(getattr(rule, "scope", None)),
                    "scope_type": getattr(
                        getattr(rule, "scope", None), "resource_type", None
                    ),
                }
                for rule in (getattr(policy, "rules", None) or [])
            ],
            "members": [],
        }
    members_res = blade.get_management_access_policies_members()
    if members_res.status_code == 200:
        for member in list(members_res.items):
            policy_name = _ref_name(getattr(member, "policy", None))
            if policy_name in policies_info:
                policies_info[policy_name]["members"].append(
                    _ref_dict(getattr(member, "member", None))
                )
    return policies_info


def generate_management_access_roles_dict(blade):
    """Return the roles a management access policy rule can grant"""
    roles_info = {}
    res = blade.get_management_access_policies_roles()
    if res.status_code != 200:
        return roles_info
    for role in list(res.items):
        roles_info[role.name] = {
            "description": getattr(role, "description", None),
            "pure_defined": getattr(role, "pure_defined", None),
        }
    return roles_info


def generate_management_authentication_policies_dict(blade):
    """Return the management authentication policies with their members"""
    policies_info = {}
    res = blade.get_management_authentication_policies()
    if res.status_code != 200:
        return policies_info
    for policy in list(res.items):
        ssh = getattr(policy, "ssh", None)
        policies_info[policy.name] = {
            "enabled": getattr(policy, "enabled", None),
            "is_local": getattr(policy, "is_local", None),
            "location": _ref_name(getattr(policy, "location", None)),
            "realms": [
                _ref_name(realm) for realm in (getattr(policy, "realms", None) or [])
            ],
            "ssh": {
                "allowed_methods": list(getattr(ssh, "allowed_methods", None) or []),
                "required_methods": list(getattr(ssh, "required_methods", None) or []),
            },
            "members": [],
        }
    members_res = blade.get_management_authentication_policies_members()
    if members_res.status_code == 200:
        for member in list(members_res.items):
            policy_name = _ref_name(getattr(member, "policy", None))
            if policy_name in policies_info:
                policies_info[policy_name]["members"].append(
                    _ref_dict(getattr(member, "member", None))
                )
    return policies_info


def generate_rapid_data_locking_dict(blade):
    """Return the Rapid Data Locking state and its KMIP server"""
    res = blade.get_rapid_data_locking()
    if res.status_code != 200:
        return {}
    settings = list(res.items)
    if not settings:
        return {}
    return {
        "enabled": getattr(settings[0], "enabled", None),
        "kmip_server": _ref_name(getattr(settings[0], "kmip_server", None)),
    }


def generate_certificate_uses_dict(blade):
    """Return, per certificate, the objects that use it

    A certificate used through a certificate group reports the group; a
    certificate nothing uses is absent.
    """
    uses_info = {}
    res = blade.get_certificates_uses()
    if res.status_code != 200:
        return uses_info
    for item in list(res.items):
        use = getattr(item, "use", None)
        uses_info.setdefault(item.name, []).append(
            {
                "name": _ref_name(use),
                "resource_type": getattr(use, "resource_type", None),
                "remote": _ref_name(getattr(use, "remote", None)),
                "group": _ref_name(getattr(item, "group", None)),
            }
        )
    return uses_info


def generate_remote_arrays_dict(blade):
    """Return the arrays in the current fleet keyed by name

    ``current_fleet_only`` is mandatory: the array answers 400 without it.
    An array that is not in a fleet returns nothing.
    """
    arrays_info = {}
    res = blade.get_remote_arrays(current_fleet_only=True)
    if res.status_code != 200:
        return arrays_info
    for array in list(res.items):
        arrays_info[array.name] = {
            "os": getattr(array, "os", None),
            "version": getattr(array, "version", None),
            "model": getattr(array, "model", None),
            "api_versions": list(getattr(array, "api_versions", None) or []),
            "is_local": getattr(array, "is_local", None),
            "topology_group": _ref_name(getattr(array, "topology_group", None)),
        }
    return arrays_info


def generate_tgroups_dict(blade):
    """Return the topology groups with their array and group members

    Members come from the members endpoint; the arrays endpoint is not used
    because it refuses a request without topology group names.
    """
    tgroups_info = {}
    res = blade.get_topology_groups()
    if res.status_code != 200:
        return tgroups_info
    for tgroup in list(res.items):
        tgroups_info[tgroup.name] = {
            "context": _ref_name(getattr(tgroup, "context", None)),
            "parent_topology_group": _ref_name(
                getattr(tgroup, "parent_topology_group", None)
            ),
            "arrays": [],
            "tgroups": [],
        }
    if not tgroups_info:
        return tgroups_info
    members_res = blade.get_topology_groups_members()
    if members_res.status_code != 200:
        return tgroups_info
    for member in list(members_res.items):
        group_name = _ref_name(getattr(member, "topology_group", None))
        member_ref = getattr(member, "member", None)
        member_name = _ref_name(member_ref)
        if group_name not in tgroups_info or not member_name:
            continue
        member_info = {
            "name": member_name,
            "status": getattr(member, "status", None),
            "status_details": getattr(member, "status_details", None),
        }
        member_type = getattr(member_ref, "resource_type", None)
        if member_type == "remote-arrays":
            tgroups_info[group_name]["arrays"].append(member_info)
        elif member_type == "topology-groups":
            tgroups_info[group_name]["tgroups"].append(member_info)
    return tgroups_info


def generate_presets_dict(blade):
    """Return the workload presets keyed by name

    Each configuration list is collated by configuration name; parameters
    carry their type, metadata and the constraints for that type.
    """
    presets_info = {}
    res = blade.get_presets_workload()
    if res.status_code != 200:
        return presets_info
    for preset in list(res.items):
        preset_name = getattr(preset, "name", None)
        if not preset_name:
            continue
        parameters = {}
        for param in getattr(preset, "parameters", None) or []:
            param_name = getattr(param, "name", None)
            if not param_name:
                continue
            param_type = getattr(param, "type", None)
            metadata = getattr(param, "metadata", None)
            constraints = getattr(param, "constraints", None)
            typed_constraints = None
            if constraints is not None and param_type:
                typed_constraints = getattr(constraints, param_type, None)
            parameters[param_name] = {
                "type": param_type,
                "description": getattr(metadata, "description", None),
                "display_name": getattr(metadata, "display_name", None),
                "subtype": getattr(metadata, "subtype", None),
                "constraints": _to_plain(typed_constraints) or {},
            }
        exports = getattr(preset, "export_configurations", None)
        presets_info[preset_name] = {
            "description": getattr(preset, "description", None),
            "workload_type": getattr(preset, "workload_type", None),
            "revision": getattr(preset, "revision", None),
            "context": _ref_name(getattr(preset, "context", None)),
            "platform_features": list(getattr(preset, "platform_features", None) or []),
            "parameters": parameters,
            "export_configurations": {
                "nfs": _collate_by_name(getattr(exports, "nfs", None)),
                "smb": _collate_by_name(getattr(exports, "smb", None)),
                "smb_share": _collate_by_name(getattr(exports, "smb_share", None)),
            },
            "workload_tags": _to_plain(getattr(preset, "workload_tags", None) or []),
        }
        for section in (
            "bucket_configurations",
            "directory_configurations",
            "volume_configurations",
            "placement_configurations",
            "qos_configurations",
            "quota_configurations",
            "snapshot_configurations",
            "lifecycle_configurations",
            "periodic_replication_configurations",
        ):
            presets_info[preset_name][section] = _collate_by_name(
                getattr(preset, section, None)
            )
    return presets_info


def generate_workloads_dict(blade, api_version):
    """Return the workloads keyed by name with their tags, space and performance

    Space arrives with the workload and performance from its own endpoint,
    both from REST 2.30; older arrays report neither. Performance is only
    requested for workloads that are not destroyed.
    """
    workloads_info = {}
    res = blade.get_workloads()
    if res.status_code != 200:
        return workloads_info
    workloads = list(res.items)
    if not workloads:
        return workloads_info
    for workload in workloads:
        preset = getattr(workload, "preset", None)
        space = getattr(workload, "space", None)
        workloads_info[workload.name] = {
            "context": _ref_name(getattr(workload, "context", None)),
            "preset": _ref_name(preset),
            "preset_revision": getattr(preset, "revision", None),
            "status": getattr(workload, "status", None),
            "status_details": list(getattr(workload, "status_details", None) or []),
            "created": _epoch_to_string(getattr(workload, "created", None)),
            "destroyed": getattr(workload, "destroyed", None),
            "time_remaining": getattr(workload, "time_remaining", None),
            "tags": [],
            "space": _to_plain(space) if space is not None else None,
            "performance": None,
        }
    tags_res = blade.get_workloads_tags()
    if tags_res.status_code == 200:
        for tag in list(tags_res.items):
            resource_name = _ref_name(getattr(tag, "resource", None))
            if resource_name in workloads_info:
                workloads_info[resource_name]["tags"].append(
                    {
                        "key": getattr(tag, "key", None),
                        "value": getattr(tag, "value", None),
                        "namespace": getattr(tag, "namespace", None),
                        "copyable": getattr(tag, "copyable", None),
                    }
                )
    live_names = [
        name for name, detail in workloads_info.items() if not detail["destroyed"]
    ]
    if live_names and LooseVersion(WORKLOAD_METRICS_API_VERSION) <= LooseVersion(
        api_version
    ):
        perf_res = blade.get_workloads_performance(names=live_names)
        if perf_res.status_code == 200:
            for perf in list(perf_res.items):
                if perf.name in workloads_info:
                    workloads_info[perf.name]["performance"] = {
                        field: getattr(perf, field, None)
                        for field in (
                            "bytes_per_op",
                            "bytes_per_read",
                            "bytes_per_write",
                            "others_per_sec",
                            "read_bytes_per_sec",
                            "reads_per_sec",
                            "usec_per_other_op",
                            "usec_per_read_op",
                            "usec_per_write_op",
                            "write_bytes_per_sec",
                            "writes_per_sec",
                            "time",
                        )
                    }
    return workloads_info


def generate_storage_class_members_dict(blade):
    """Return the storage class of each fleet member array"""
    members_info = {}
    res = blade.get_storage_classes_members()
    if res.status_code != 200:
        return members_info
    for item in list(res.items):
        member_name = _ref_name(getattr(item, "member", None))
        if member_name:
            members_info[member_name] = _ref_name(getattr(item, "storage_class", None))
    return members_info


def generate_realm_connections_dict(blade):
    """Return the realm connections keyed by local realm, then remote realm"""
    connections_info = {}
    res = blade.get_realm_connections()
    if res.status_code != 200:
        return connections_info
    for connection in list(res.items):
        local_realm = _ref_name(getattr(connection, "local_realm", None))
        remote_realm = _ref_name(getattr(connection, "remote_realm", None))
        if not local_realm or not remote_realm:
            continue
        connections_info.setdefault(local_realm, {})[remote_realm] = {
            "status": getattr(connection, "status", None),
        }
    return connections_info


def generate_remote_realms_dict(blade):
    """Return the realms on connected arrays and the arrays that hold them"""
    realms_info = {}
    res = blade.get_remote_realms()
    if res.status_code != 200:
        return realms_info
    for realm in list(res.items):
        realms_info[realm.name] = {
            "arrays": [
                _ref_name(array) for array in (getattr(realm, "arrays", None) or [])
            ],
        }
    return realms_info


def generate_realm_connection_keys_dict(blade, realms):
    """Return when the outstanding connection keys of each realm were made
    and when they expire

    The key itself is never reported. Keys are read realm by realm; a realm
    whose keys cannot be read (a destroyed realm, for example) is left out.
    """
    keys_info = {}
    for realm_name in realms:
        res = blade.get_realm_connections_connection_key(realm_names=[realm_name])
        if res.status_code != 200:
            continue
        keys_info[realm_name] = [
            {
                "created": getattr(key, "created", None),
                "expires": getattr(key, "expires", None),
            }
            for key in list(res.items)
        ]
    return keys_info


# File locks, lock clients, file sessions and SMB open files (the read-back
# for purefb_fs_lock). Locks need REST 2.8, sessions 2.10, open files 2.17.
FILE_LOCKS_API_VERSION = "2.8"
FILE_SESSIONS_API_VERSION = "2.10"
OPEN_FILES_API_VERSION = "2.17"


def generate_file_locks_dict(blade):
    """Return the active file locks, lock clients, file sessions and open files.

    Point-in-time data that changes as clients work. Open files are only
    tracked for SMB, so they are queried with protocols=smb.
    """
    api_version = get_rest_api_version(blade)
    info = {
        "file_locks": {},
        "file_lock_clients": [],
        "file_sessions": {},
        "open_files": {},
    }
    res = blade.get_file_systems_locks()
    if res.status_code == 200:
        for lock in list(res.items):
            lock_range = getattr(lock, "range", None)
            info["file_locks"][lock.name] = {
                "access_type": getattr(lock, "access_type", None),
                "client": _ref_name(getattr(lock, "client", None)),
                "created_at": getattr(lock, "created_at", None),
                "file_system": _ref_name(getattr(lock, "source", None)),
                "inode": getattr(lock, "inode", None),
                "path": getattr(lock, "path", None),
                "protocol": getattr(lock, "protocol", None),
                "range": (
                    None
                    if lock_range is None
                    else {
                        "length": getattr(lock_range, "length", None),
                        "offset": getattr(lock_range, "offset", None),
                    }
                ),
            }
    res = blade.get_file_systems_locks_clients()
    if res.status_code == 200:
        names = [_ref_name(client) for client in list(res.items)]
        info["file_lock_clients"] = sorted(name for name in names if name)
    if LooseVersion(FILE_SESSIONS_API_VERSION) <= LooseVersion(api_version):
        res = blade.get_file_systems_sessions()
        if res.status_code == 200:
            for session in list(res.items):
                info["file_sessions"][session.name] = {
                    "authentication": getattr(session, "authentication", None),
                    "client": _ref_name(getattr(session, "client", None)),
                    "connection_time": getattr(session, "connection_time", None),
                    "idle_time": getattr(session, "idle_time", None),
                    "opens": getattr(session, "opens", None),
                    "port": getattr(session, "port", None),
                    "protocol": getattr(session, "protocol", None),
                    "user": _ref_name(getattr(session, "user", None)),
                }
    if LooseVersion(OPEN_FILES_API_VERSION) <= LooseVersion(api_version):
        res = blade.get_file_systems_open_files(protocols=["smb"])
        if res.status_code == 200:
            for open_file in list(res.items):
                info["open_files"][open_file.id] = {
                    "client": _ref_name(getattr(open_file, "client", None)),
                    "file_system": _ref_name(getattr(open_file, "source", None)),
                    "lock_count": getattr(open_file, "lock_count", None),
                    "mode": getattr(open_file, "mode", None),
                    "path": getattr(open_file, "path", None),
                    "session": _ref_name(getattr(open_file, "session", None)),
                    "user": _ref_name(getattr(open_file, "user", None)),
                }
    return info


def generate_support_dict(blade):
    """Return the retained self-diagnostics runs, the diagnostics tool version
    and a summary of the system manifest.

    Requires REST API 2.16+ (SUPPORT_DIAGNOSTICS_API_VERSION); callers gate
    on the API version. The array keeps the last 10 runs only, keyed here by
    run index. Per-test results are not included - they belong to
    purefb_support_diagnostics state=report. The tool version read-back needs
    REST API 2.24+ and the system manifest REST API 2.26+; both are empty on
    older arrays. The manifest is one JSON document of tens of kilobytes, most
    of it the hardware component tree, so the header fields and the space
    summary are reported and the components are counted rather than listed.
    """
    api_version = get_rest_api_version(blade)
    support_info = {"diagnostics": {}, "diagnostics_settings": {}, "manifest": {}}
    res = blade.get_support_diagnostics()
    if res.status_code == 200:
        for run in list(res.items):
            period = getattr(run, "analysis_period", None)
            counts = {"info": 0, "warning": 0, "critical": 0}
            for entry in getattr(run, "severity_count", None) or []:
                severity = getattr(entry, "severity", None)
                if severity:
                    counts[severity] = getattr(entry, "count", None) or 0
            support_info["diagnostics"][str(getattr(run, "index", ""))] = {
                "task_id": getattr(run, "task_id", None),
                "status": getattr(run, "status", None),
                "version": getattr(run, "version", None),
                "start_time": getattr(run, "start_time", None),
                "analysis_period_start": getattr(period, "start_time", None),
                "analysis_period_end": getattr(period, "end_time", None),
                "severity_count": counts,
            }
    if LooseVersion(SUPPORT_DIAGNOSTICS_SETTINGS_API_VERSION) <= LooseVersion(
        api_version
    ):
        res = blade.get_support_diagnostics_settings()
        if res.status_code == 200:
            settings = next(iter(list(res.items)), None)
            if settings is not None:
                support_info["diagnostics_settings"] = {
                    "version": getattr(settings, "version", None),
                    "last_updated": getattr(settings, "last_updated", None),
                }
    if LooseVersion(MANIFEST_API_VERSION) <= LooseVersion(api_version):
        res = blade.get_support_system_manifest()
        if res.status_code == 200:
            item = next(iter(list(res.items)), None)
            raw = getattr(item, "system_manifest", None) if item else None
            manifest = {}
            if isinstance(raw, str):
                try:
                    manifest = json.loads(raw)
                except ValueError:
                    manifest = {}
            elif isinstance(raw, dict):
                manifest = raw
            for field in (
                "manifest_version",
                "manifest_source",
                "product_family",
                "product_model",
                "purity_version",
                "array_name",
                "appliance_id",
                "domain",
                "time_zone",
                "timestamp",
                "space",
            ):
                support_info["manifest"][field] = manifest.get(field)
            components = manifest.get("components")
            support_info["manifest"]["component_count"] = (
                len(components) if isinstance(components, (list, dict)) else None
            )
    return support_info


def generate_eviction_policies_dict(blade):
    """Data eviction policies (REST 2.21) with their attached file systems."""
    policies_info = {}
    # attachments are matched to their policy by its id
    names_by_id = {}

    res = blade.get_data_eviction_policies()
    if res.status_code != 200:
        return policies_info
    for policy in list(res.items):
        policies_info[policy.name] = {
            "local": getattr(policy, "is_local", None),
            "enabled": getattr(policy, "enabled", None),
            "keep_size": getattr(policy, "keep_size", None),
            "realms": _realm_names(policy),
            "file_systems": [],
        }
        if isinstance(getattr(policy, "id", None), str):
            names_by_id[policy.id] = policy.name

    res = blade.get_data_eviction_policies_file_systems()
    if res.status_code == 200:
        for member in list(res.items):
            policy_name = _policy_name_of(getattr(member, "policy", None), names_by_id)
            if policy_name in policies_info:
                policies_info[policy_name]["file_systems"].append(
                    _realm_qualified(
                        getattr(getattr(member, "member", None), "name", None),
                        policy_name,
                    )
                )

    return policies_info


def generate_telemetry_policies_dict(blade):
    policies_info = {}

    for policy in blade.get_telemetry_metrics_policies().items:
        policies_info[policy.name] = {
            "enabled": getattr(policy, "enabled", None),
            "is_local": getattr(policy, "is_local", None),
            "location": getattr(getattr(policy, "location", None), "name", None),
            "realms": [
                getattr(realm, "name", None)
                for realm in getattr(policy, "realms", None) or []
            ],
            "version": getattr(policy, "version", None),
            "targets": [
                getattr(target, "name", None)
                for target in getattr(policy, "targets", None) or []
            ],
            "rules": [
                {
                    "name": getattr(rule, "name", None),
                    "collection": getattr(
                        getattr(rule, "collection", None), "name", None
                    ),
                    "resolution": getattr(rule, "resolution", None),
                    "index": getattr(rule, "index", None),
                }
                for rule in getattr(policy, "rules", None) or []
            ],
            "arrays": [],
        }

    for member in blade.get_telemetry_metrics_policies_arrays().items:
        policy_name = getattr(getattr(member, "policy", None), "name", None)
        if policy_name in policies_info:
            policies_info[policy_name]["arrays"].append(
                getattr(getattr(member, "member", None), "name", None)
            )

    return policies_info


def generate_telemetry_collections_dict(blade):
    collections_info = {}

    for collection in blade.get_telemetry_metrics_collections().items:
        collections_info[collection.name] = {
            "default_resolution": getattr(collection, "default_resolution", None),
            "supported_resolutions": list(
                getattr(collection, "supported_resolutions", None) or []
            ),
            "metrics": [],
        }

    for membership in blade.get_telemetry_metrics_collections_metrics().items:
        group = getattr(getattr(membership, "group", None), "name", None)
        if group in collections_info:
            collections_info[group]["metrics"].append(
                getattr(getattr(membership, "member", None), "name", None)
            )

    return collections_info


def generate_software_dict(blade, api_version):
    """Software catalogue, packages, bundles, checks, patches and upgrades

    The endpoints arrived in different releases, so each group is gated on
    its own. Checks, installations and steps repeat their names, so they are
    keyed on id. Times are reported as the array returns them.
    """
    software_info = {
        "versions": {},
        "packages": {},
        "bundles": {},
        "checks": {},
        "patches": {},
        "installations": {},
        "installation_steps": {},
    }
    if LooseVersion(SOFTWARE_CHECK_API_VERSION) <= LooseVersion(api_version):
        res = blade.get_software_check()
        if res.status_code == 200:
            for task in list(res.items):
                software_info["checks"][task.id] = {
                    "name": getattr(task, "name", None),
                    "status": getattr(task, "status", None),
                    "software_name": getattr(task, "software_name", None),
                    "software_version": getattr(task, "software_version", None),
                    "software_upgrade_hops": list(
                        getattr(task, "software_upgrade_hops", None) or []
                    ),
                    "start_time": getattr(task, "start_time", None),
                    "end_time": getattr(task, "end_time", None),
                    "details": getattr(task, "details", None),
                    "checks": [
                        {
                            "name": getattr(check, "name", None),
                            "status": getattr(check, "status", None),
                            "details": getattr(check, "details", None),
                        }
                        for check in (getattr(task, "checks", None) or [])
                    ],
                }
    if LooseVersion(SOFTWARE_BUNDLE_API_VERSION) <= LooseVersion(api_version):
        res = blade.get_software_bundle()
        if res.status_code == 200:
            for bundle in list(res.items):
                software_info["bundles"][bundle.id] = {
                    "source": getattr(bundle, "source", None),
                    "status": getattr(bundle, "status", None),
                    "software_name": getattr(bundle, "software_name", None),
                    "software_version": getattr(bundle, "software_version", None),
                    "download_progress": getattr(bundle, "download_progress", None),
                    "bytes_downloaded": getattr(bundle, "bytes_downloaded", None),
                    "bytes_total": getattr(bundle, "bytes_total", None),
                    "created": getattr(bundle, "created", None),
                    "details": getattr(bundle, "details", None),
                }
        res = blade.get_software_patches()
        if res.status_code == 200:
            for patch in list(res.items):
                software_info["patches"][patch.name] = {
                    "status": getattr(patch, "status", None),
                    "progress": getattr(patch, "progress", None),
                    "description": getattr(patch, "description", None),
                    "details": getattr(patch, "details", None),
                    "alert_code": getattr(patch, "alert_code", None),
                    "ha_reduction_required": getattr(
                        patch, "ha_reduction_required", None
                    ),
                }
    if LooseVersion(SOFTWARE_API_VERSION) <= LooseVersion(api_version):
        res = blade.get_software_versions()
        if res.status_code == 200:
            for version in list(res.items):
                software_info["versions"][version.version] = {
                    "name": getattr(version, "name", None),
                    "release_family": getattr(version, "release_family", None),
                    "details": getattr(version, "details", None),
                    "upgrade_hops": list(getattr(version, "upgrade_hops", None) or []),
                }
        res = blade.get_software()
        if res.status_code == 200:
            for package in list(res.items):
                software_info["packages"][package.version] = {
                    "id": getattr(package, "id", None),
                    "name": getattr(package, "name", None),
                    "status": getattr(package, "status", None),
                    "progress": getattr(package, "progress", None),
                    "details": getattr(package, "details", None),
                    "payload_id": getattr(package, "payload_id", None),
                    "upgrade_hops": list(getattr(package, "upgrade_hops", None) or []),
                }
        res = blade.get_software_installations()
        if res.status_code == 200:
            for installation in list(res.items):
                software_info["installations"][installation.id] = {
                    "name": getattr(installation, "name", None),
                    "status": getattr(installation, "status", None),
                    "mode": getattr(installation, "mode", None),
                    "software": getattr(
                        getattr(installation, "software", None), "id", None
                    ),
                    "current_step_id": getattr(installation, "current_step_id", None),
                    "start_time": getattr(installation, "start_time", None),
                    "end_time": getattr(installation, "end_time", None),
                    "details": getattr(installation, "details", None),
                    "override_checks": [
                        {
                            "name": getattr(check, "name", None),
                            "args": getattr(check, "args", None),
                        }
                        for check in (
                            getattr(installation, "override_checks", None) or []
                        )
                    ],
                    "upgrade_parameters": list(
                        getattr(installation, "upgrade_parameters", None) or []
                    ),
                }
        res = blade.get_software_installation_steps()
        if res.status_code == 200:
            for step in list(res.items):
                software_info["installation_steps"][step.id] = {
                    "name": getattr(step, "name", None),
                    "description": getattr(step, "description", None),
                    "details": getattr(step, "details", None),
                    "status": getattr(step, "status", None),
                    "hop_version": getattr(step, "hop_version", None),
                    "installation": getattr(
                        getattr(step, "installation", None), "id", None
                    ),
                    "start_time": getattr(step, "start_time", None),
                    "end_time": getattr(step, "end_time", None),
                    "checks": [
                        {
                            "name": getattr(check, "name", None),
                            "status": getattr(check, "status", None),
                            "overridable": getattr(check, "overridable", None),
                            "details": getattr(check, "details", None),
                        }
                        for check in (getattr(step, "checks", None) or [])
                    ],
                }
    return software_info


def main():
    argument_spec = purefb_argument_spec()
    argument_spec.update(
        dict(gather_subset=dict(default="minimum", type="list", elements="str"))
    )

    module = AnsibleModule(argument_spec, supports_check_mode=True)

    blade = get_system(module)
    unserved = _guard_reads(blade)
    api_version = get_rest_api_version(blade)

    if not module.params["gather_subset"]:
        module.params["gather_subset"] = ["minimum"]
    subset = [test.lower() for test in module.params["gather_subset"]]
    valid_subsets = (
        "all",
        "minimum",
        "config",
        "performance",
        "capacity",
        "network",
        "subnets",
        "lags",
        "filesystems",
        "snapshots",
        "buckets",
        "arrays",
        "replication",
        "policies",
        "accounts",
        "admins",
        "ad",
        "kerberos",
        "drives",
        "servers",
        "fleet",
        "realms",
        "clients",
        "locks",
        "support",
        "legal_holds",
        "connections",
        "telemetry",
        "software",
    )
    subset_test = (test in valid_subsets for test in subset)
    if not all(subset_test):
        module.fail_json(
            msg="value must gather_subset must be one or more of: %s, got: %s"
            % (",".join(valid_subsets), ",".join(subset))
        )

    try:
        info = _gather(blade, api_version, subset, unserved)
    except _ReadFailure as failure:
        module.fail_json(msg=str(failure))
    else:
        warning = unserved.warning()
        if warning:
            module.warn(warning)
        module.exit_json(changed=False, purefb_info=info)


def _gather(blade, api_version, subset, unserved):
    """The information of the subsets asked for

    ``unserved`` is told which section each read the array refused belongs
    to: the section stored next, or the one named where a section is added
    to after it was stored.
    """
    info = _Sections(unserved)

    if "minimum" in subset or "all" in subset:
        info["default"] = generate_default_dict(blade)
    if "performance" in subset or "all" in subset:
        info["performance"] = generate_perf_dict(blade)
    if "config" in subset or "all" in subset:
        info["config"] = generate_config_dict(blade)
    if "capacity" in subset or "all" in subset:
        info["capacity"] = generate_capacity_dict(blade, api_version)
    if "lags" in subset or "all" in subset:
        info["lag"] = generate_lag_dict(blade)
    if "network" in subset or "all" in subset:
        info["network"] = generate_network_dict(blade)
    # Connectors, their counters, the RoCE settings and the LLDP neighbours
    # are keyed by port name, which never matches a VIP name, so they sit
    # beside `network` rather than inside it.
    if ("network" in subset or "all" in subset) and LooseVersion(
        CONNECTORS_API_VERSION
    ) <= LooseVersion(api_version):
        info["network_connectors"] = generate_network_connectors_dict(blade)
        info["network_connector_performance"] = (
            generate_network_connector_performance_dict(blade)
        )
        info["network_connector_settings"] = generate_network_connector_settings_dict(
            blade
        )
        if LooseVersion(NEIGHBOR_API_VERSION) <= LooseVersion(api_version):
            info["lldp_neighbors"] = generate_lldp_neighbors_dict(blade)
    # `connections` is a volatile, potentially large table: gathered only
    # when asked for by name, never as part of `all`.
    if "connections" in subset and LooseVersion(NETSTAT_API_VERSION) <= LooseVersion(
        api_version
    ):
        info["connections"] = generate_connections_list(blade)
    if "subnets" in subset or "all" in subset:
        info["subnet"] = generate_subnet_dict(blade)
    if "filesystems" in subset or "all" in subset:
        exports_list = None
        if LooseVersion(SERVERS_API_VERSION) <= LooseVersion(api_version):
            exports_list = generate_file_system_exports_dict(blade)
            info["file_system_exports"] = exports_list
        worm_policies = None
        if LooseVersion(WORM_API_VERSION) <= LooseVersion(api_version):
            worm_policies = generate_fs_worm_policies_dict(blade)
        info["filesystems"] = generate_fs_dict(
            blade, exports_list, api_version, worm_policies
        )
        if LooseVersion(JUNCTION_API_VERSION) <= LooseVersion(api_version):
            info["junctions"] = generate_fs_junctions_dict(blade)
    if "admins" in subset or "all" in subset:
        info["admins"] = generate_admin_dict(blade)
        if LooseVersion(PUBLIC_KEYS_API_VERSION) <= LooseVersion(api_version):
            info["public_keys"] = generate_public_keys_dict(blade)
    if "snapshots" in subset or "all" in subset:
        info["snapshots"] = generate_snap_dict(blade)
    if "buckets" in subset or "all" in subset:
        info["buckets"] = generate_bucket_dict(blade, api_version)
        info["object_store_virtual_hosts"] = generate_object_store_virtual_hosts_dict(
            blade
        )
    if "policies" in subset or "all" in subset:
        info["policies"] = generate_all_policies_dict(blade)
        info["snapshot_policies"] = generate_policies_dict(blade)
        # snapshot policies share the membership gathered by the policies
        # view, so no second members call is made
        for name, snap_policy in info["snapshot_policies"].items():
            if "members" in info["policies"].get(name, {}):
                snap_policy["members"] = info["policies"][name]["members"]
    if "arrays" in subset or "all" in subset:
        info["arrays"] = generate_array_conn_dict(blade)
    if "replication" in subset or "all" in subset:
        info["file_replication"] = generate_file_repl_dict(blade)
        info["bucket_replication"] = generate_bucket_repl_dict(blade)
        info["snap_transfers"] = generate_snap_transfer_dict(blade)
        info["fs_replica_transfers"] = generate_fs_repl_transfer_dict(blade)
        info["remote_credentials"] = generate_remote_creds_dict(blade)
        info["targets"] = generate_targets_dict(blade)
    if "accounts" in subset or "all" in subset:
        info["accounts"] = generate_object_store_accounts_dict(blade, api_version)
        if LooseVersion(S3_EXPORT_API_VERSION) <= LooseVersion(api_version):
            info["object_store_account_exports"] = (
                generate_object_store_account_exports_dict(blade)
            )
        if LooseVersion(OBJECT_ROLES_API_VERSION) <= LooseVersion(api_version):
            info["object_store_roles"] = generate_object_store_roles_dict(blade)
    if "ad" in subset or "all" in subset:
        info["active_directory"] = generate_ad_dict(blade)
    if "kerberos" in subset or "all" in subset:
        info["kerberos"] = generate_kerb_dict(blade)
    if "policies" in subset or "all" in subset:
        info["access_policies"] = generate_object_store_access_policies_dict(blade)
        if LooseVersion(PUBLIC_API_VERSION) <= LooseVersion(api_version):
            info["bucket_access_policies"] = generate_bucket_access_policies_dict(blade)
            info["bucket_cross_origin_policies"] = (
                generate_bucket_cross_object_policies_dict(blade)
            )
        info["export_policies"] = generate_nfs_export_policies_dict(blade)
        if LooseVersion(SMB_CLIENT_API_VERSION) <= LooseVersion(api_version):
            # share_policies has always held the SMB *client* policies; it is
            # kept for backwards compatibility alongside the correct key.
            client_policies = generate_smb_client_policies_dict(blade)
            info.update(
                {
                    "smb_client_policies": client_policies,
                    "share_policies": client_policies,
                }
            )
            info["smb_share_policies"] = generate_smb_share_policies_dict(blade)
        if LooseVersion(NAP_API_VERSION) <= LooseVersion(api_version):
            info["network_access_policies"] = generate_network_access_policies_dict(
                blade
            )
        if LooseVersion(WORM_API_VERSION) <= LooseVersion(api_version):
            info["worm_data_policies"] = generate_worm_data_policies_dict(blade)
        if LooseVersion(PASSWORD_POLICY_API_VERSION) <= LooseVersion(api_version):
            info["password_policies"] = generate_password_policies_dict(blade)
        if LooseVersion(FLEET_API_VERSION) <= LooseVersion(api_version):
            info["fleet"] = generate_fleet_dict(blade)
        if LooseVersion(TLS_API_VERSION) <= LooseVersion(api_version):
            info["tls_policies"] = generate_tls_policies_dict(blade)
        if LooseVersion(SSH_CA_API_VERSION) <= LooseVersion(api_version):
            info["ssh_ca_policies"] = generate_ssh_ca_policies_dict(blade)
        if LooseVersion(S3_EXPORT_API_VERSION) <= LooseVersion(api_version):
            info["s3_export_policies"] = generate_s3_export_policies_dict(blade)
        if LooseVersion(QUOTA_POLICY_API_VERSION) <= LooseVersion(api_version):
            info["quota_policies"] = generate_quota_policies_dict(blade)
        if LooseVersion(EVICTION_API_VERSION) <= LooseVersion(api_version):
            info["eviction_policies"] = generate_eviction_policies_dict(blade)
    if ("realms" in subset or "all" in subset) and LooseVersion(
        REALMS_API_VERSION
    ) <= LooseVersion(api_version):
        info["realms"] = generate_realms_dict(blade)
        info["resource_accesses"] = generate_resource_accesses_dict(blade)
    if ("drives" in subset or "all" in subset) and LooseVersion(
        DRIVES_API_VERSION
    ) <= LooseVersion(api_version):
        info["drives"] = generate_drives_dict(blade)
    # `fleet` is a documented subset of its own; until now the data was only
    # produced as part of `policies`, so gather_subset=fleet returned nothing.
    if ("fleet" in subset or "all" in subset) and LooseVersion(
        FLEET_API_VERSION
    ) <= LooseVersion(api_version):
        info["fleet"] = generate_fleet_dict(blade)
    if ("servers" in subset or "all" in subset) and LooseVersion(
        SERVERS_API_VERSION
    ) <= LooseVersion(api_version):
        info["servers"] = generate_servers_dict(blade)
    if ("telemetry" in subset or "all" in subset) and LooseVersion(
        TELEMETRY_API_VERSION
    ) <= LooseVersion(api_version):
        info["telemetry_targets"] = generate_telemetry_targets_dict(blade)
        info["telemetry_policies"] = generate_telemetry_policies_dict(blade)
        info["telemetry_collections"] = generate_telemetry_collections_dict(blade)
    # `clients` samples the array for several seconds per protocol and lists
    # S3 clients per connection, so it is opt-in and not part of `all`.
    if "clients" in subset:
        info["clients"] = generate_clients_dict(blade, api_version)
    if ("locks" in subset or "all" in subset) and LooseVersion(
        FILE_LOCKS_API_VERSION
    ) <= LooseVersion(api_version):
        info.update(generate_file_locks_dict(blade))
    if "software" in subset or "all" in subset:
        info["software"] = generate_software_dict(blade, api_version)
    if ("support" in subset or "all" in subset) and LooseVersion(
        SUPPORT_DIAGNOSTICS_API_VERSION
    ) <= LooseVersion(api_version):
        info["support"] = generate_support_dict(blade)
    if ("legal_holds" in subset or "all" in subset) and LooseVersion(
        LEGAL_HOLD_API_VERSION
    ) <= LooseVersion(api_version):
        info["legal_holds"] = generate_legal_holds_dict(blade)
    # Security, identity and fleet read-back. This runs after the base
    # subsets so that the config and fleet sections it adds to exist.
    if "admins" in subset or "all" in subset:
        info["admin_cache"] = generate_admin_cache_dict(blade)
    if "config" in subset or "all" in subset:
        info["config"]["certificate_uses"] = generate_certificate_uses_dict(blade)
        if LooseVersion(KMIP_API_VERSION) <= LooseVersion(api_version):
            info["config"]["rapid_data_locking"] = generate_rapid_data_locking_dict(
                blade
            )
        unserved.settle("config")
    if "policies" in subset or "all" in subset:
        if LooseVersion(MAP_API_VERSION) <= LooseVersion(api_version):
            info["management_access_policies"] = (
                generate_management_access_policies_dict(blade)
            )
        if LooseVersion(MGMT_AUTH_API_VERSION) <= LooseVersion(api_version):
            info["management_authentication_policies"] = (
                generate_management_authentication_policies_dict(blade)
            )
        if LooseVersion(MAP_ROLES_API_VERSION) <= LooseVersion(api_version):
            info["management_access_roles"] = generate_management_access_roles_dict(
                blade
            )
    # Fleet members gain the detail the array reports for them whichever
    # subset produced the fleet key; an array that is not in a fleet is
    # not asked about remote arrays at all.
    if info.get("fleet"):
        remote_arrays = generate_remote_arrays_dict(blade)
        unserved.settle("fleet")
        for fleet in info["fleet"].values():
            for member_name, member in fleet.get("members", {}).items():
                member.update(remote_arrays.get(member_name, {}))
    if ("fleet" in subset or "all" in subset) and LooseVersion(
        FLEET_API_VERSION
    ) <= LooseVersion(api_version):
        if LooseVersion(WORKLOAD_API_VERSION) <= LooseVersion(api_version):
            info["presets"] = generate_presets_dict(blade)
            info["workloads"] = generate_workloads_dict(blade, api_version)
        if LooseVersion(TGROUP_API_VERSION) <= LooseVersion(api_version):
            info["tgroups"] = generate_tgroups_dict(blade)
        if LooseVersion(STORAGE_CLASS_API_VERSION) <= LooseVersion(api_version):
            info["storage_class_members"] = generate_storage_class_members_dict(blade)
    if ("realms" in subset or "all" in subset) and LooseVersion(
        REALM_CONNECTION_API_VERSION
    ) <= LooseVersion(api_version):
        info["realm_connections"] = generate_realm_connections_dict(blade)
        info["remote_realms"] = generate_remote_realms_dict(blade)
        info["realm_connection_keys"] = generate_realm_connection_keys_dict(
            blade, info.get("realms", {})
        )
    return dict(info)


if __name__ == "__main__":
    main()
