=================================
Everpure.Flashblade Release Notes
=================================

.. contents:: Topics

v1.30.0
=======

Release Summary
---------------

Release 1.30.0 brings realm support to the modules that manage objects a realm can hold, check
mode that agrees with the real run, clear failures for an identity limited to a realm, new modules
and new options, among them ``state=copy`` of ``purefb_snap``, ``quiesce`` and ``worm_policy`` of
``purefb_fs``, ``access_policies`` of ``purefb_apiclient``, service accounts in ``purefb_user``,
``servers`` of ``purefb_virtualhost`` and a fleet ``context`` for ``purefb_dns`` and ``purefb_ntp``.

Upgrade notes:

- ``py-pure-client`` 1.97.0 or later is required.
- Names. A name that holds a comma or ``*`` fails the task before the array is contacted, wherever
  the array would read it as a list or a pattern. Use one task per object.
- A read the array refuses fails the task instead of being taken for "absent" or an empty result.
  ``purefb_info`` returns the entries of such a read empty and names them in one warning.
- ``state: absent`` reports no change, with a message, when the parent object does not exist, in
  ``purefb_bucket``, ``purefb_s3user``, ``purefb_bucket_access``, ``purefb_lifecycle``,
  ``purefb_userpolicy`` and ``purefb_remote_cred``.
- Check mode. ``state: test`` of ``purefb_syslog``, ``purefb_snmp_mgr`` and ``purefb_alert`` sends
  nothing. Check mode now reads the objects a task depends on, so a whole-playbook ``--check`` can
  fail at a task whose dependency an earlier task would create, such as the policies of a
  ``purefb_s3user`` task.
- ``purefb_s3acc``. A new account takes the array's defaults for ``block_new_public_policies`` and
  ``block_public_access`` when the task omits them. Set both to ``false`` where public access is
  wanted.
- ``purefb_bucket``. ``quota`` is ``0`` or a whole number with one unit letter, and a new bucket
  without ``quota`` or ``hard_limit`` takes the bucket defaults of its account.
- ``purefb_bucket_replica``. ``cascading`` has no default and applies on create only.
- ``purefb_s3user``. A policy that does not exist fails the task, and a new user is not created.
- ``purefb_saml``. ``enabled``, ``sign_request`` and ``encrypt_asserts`` are sent only when the
  task sets them, and ``x509_cert`` is the name of a certificate, not its text.
- ``purefb_network``. ``services`` is applied to an existing interface when the task sets it.
- ``purefb_virtualhost``. A create without ``servers`` names the default object store server and
  is refused when there is none, and the module no longer stops at ten virtual hosts.
- Tasks that reported ok and now fail, among them ``rename`` of a ``purefb_export`` export or a
  ``purefb_policy`` policy that exists under neither name, ``state: present`` of ``purefb_snap``
  on a missing or destroyed file system and of ``purefb_ds`` on a missing directory service,
  ``state: test`` of a missing object in ``purefb_ad``, ``purefb_saml`` and ``purefb_syslog``,
  ``state: keystate`` of ``purefb_s3user`` for a missing access key, and a ``directory_service``
  of ``purefb_server`` that differs from the one the server has.
- ``purefb_lag``. An empty ``ports`` is refused.
- ``purefb_fleet``. ``member_api`` is masked in task output.
- Active Directory. ``purefb_ad`` addresses an account on a named ``server`` as ``server::name``
  and does not adopt an account that 1.29.0 created with ``server`` set. ``state: rotate`` of
  ``purefb_keytabs`` needs ``ad_account`` when the array has several accounts.

Minor Changes
-------------

- collection - py-pure-client 1.97.0 or later is now required.
- collection - the README installation section now leads with Red Hat Ansible Automation Hub.
- purefb_ad - add ``ca_certificate`` and ``ca_certificate_group`` to pin the CA that validates the directory, global catalog and Kerberos servers (REST 2.27).
- purefb_apiclient - add ``access_policies`` to create an API client with one or more management access policies (REST 2.19).
- purefb_apiclient - documentation says that API clients are array-level objects that take no realm-qualified ``name``.
- purefb_apiclient - warn when an option fixed at creation differs on an existing client; ``token_ttl`` has no argument default and 86400 still applies on create.
- purefb_banner - add ``context`` to manage the login banner of another fleet member (REST 2.30).
- purefb_bladename - add ``context`` to rename a fleet member through another array in the fleet (REST 2.30).
- purefb_bucket - a task that sets both public-access blocks to ``false`` on a bucket without a public rule says that the bucket is not public.
- purefb_certs - documentation describes the ``realm::certificate`` form of ``name`` for a certificate in a realm.
- purefb_dns - add ``ca_certificate`` and ``ca_certificate_group`` to validate DNS over HTTPS nameservers (REST 2.25).
- purefb_dns - add ``context`` to manage a DNS configuration on another fleet member (REST 2.25).
- purefb_dns - documentation describes a configuration in a realm, named ``realm::name``.
- purefb_dsrole - ``role`` now ensures the management access policy of the same name is attached to the mapping and leaves other attached policies in place.
- purefb_dsrole - add ``name`` and ``policies`` to create and delete custom role mappings with a list of management access policies (REST 2.19).
- purefb_export - documentation describes exports of a file system in a realm and has an example for one.
- purefb_fleet - add ``member_name`` to remove members from the coordinator alone.
- purefb_fleet - add ``members``, with ``member_username``, ``member_password``, ``validate_certificates``, ``wait`` and ``timeout``, to join arrays to the fleet in one batch (REST 2.27).
- purefb_fs - add ``quiesce`` and ``abort_quiesce`` for the planned failover of a replicated filesystem (REST 2.28).
- purefb_fs - add ``worm_policy`` and ``eradication_mode`` to create WORM-protected filesystems (REST 2.15); both are set at creation only.
- purefb_fs_replica - add ``link_type`` to create ``partial-replica`` links and ``replicate_now`` to synchronise one (REST 2.17).
- purefb_fs_replica - add ``remote_default_exports`` to choose the default exports of the remote filesystem when a replica link is created (REST 2.25).
- purefb_fs_replica - documentation describes the ``realm::name`` form of ``name`` and ``policy`` and the supported targets.
- purefb_hardware - add ``port_speed`` and ``lanes_per_port`` for 200Gb and 400Gb port configurations (REST 2.20).
- purefb_hardware - connectors are managed through ``/network-interfaces/connectors`` on REST 2.17 and later, with the older endpoint as fallback.
- purefb_info - ``arrays`` entries report ``connection_paths``, the network paths of each array connection.
- purefb_info - ``config.saml2sso`` reports the services, binding, entity IDs, URLs and certificate references of each identity provider.
- purefb_info - ``policies`` and ``snapshot_policies`` entries report ``members`` with ``name`` and ``resource_type`` (REST 2.2).
- purefb_info - ``remote_assist`` reports ``edge_management_enabled`` and ``edge_agent_update_enabled`` (REST 2.18).
- purefb_info - ``tls_policies`` entries report ``array_wide``, true when the policy applies to the array as a whole rather than to individual network interfaces.
- purefb_info - ``worm_data_policies`` reports ``commit_mode`` and ``autocommit_config`` (REST 2.29).
- purefb_info - add ``admin_cache``, ``certificate_uses``, ``rapid_data_locking``, ``management_access_policies``, ``management_access_roles`` and ``management_authentication_policies``.
- purefb_info - add ``realm_connections`` and ``remote_realms`` to the realms subset.
- purefb_info - add the ``telemetry`` subset with telemetry targets, metrics policies and metrics collections (REST 2.29).
- purefb_info - add the opt-in ``clients`` subset (not part of ``all``) with per-client NFS and S3 performance.
- purefb_info - add the opt-in ``connections`` subset (not part of ``all``) with the current TCP connections of the array (REST 2.18).
- purefb_info - buckets and object store accounts report ``shared_space`` and ``total_used_space``, and each ``capacity`` block ``total_used``.
- purefb_info - file systems, accounts, account exports, virtual hosts, certificates, DNS, Active Directory accounts, servers, interfaces and policies report ``realms``.
- purefb_info - lifecycle rules now report ``keep_previous_versions_count`` and ``tags``.
- purefb_info - report ``ca_certificate`` and ``ca_certificate_group`` in the ``active_directory`` subset.
- purefb_info - report ``default_object_server`` for each realm in the ``realms`` subset.
- purefb_info - the ``admins`` and ``config`` subsets report ``management_access_policies`` (REST 2.19).
- purefb_info - the ``admins`` subset reports ``admin_type`` and ``authorization_model`` (REST 2.24) and always carries ``token_created`` and ``token_expires``.
- purefb_info - the ``config`` subset adds ``directory_services``, ``local_directory_services`` (REST 2.24) and ``saml2_idps``.
- purefb_info - the ``config`` subset reports ``ca_certificate`` and ``ca_certificate_group`` for each DNS configuration.
- purefb_info - the ``filesystems`` subset reports ``eradication_mode`` and ``worm_policy`` of each filesystem (REST 2.15).
- purefb_info - the ``filesystems`` subset reports ``junctions`` and the ``policies`` subset ``quota_policies`` and ``eviction_policies``.
- purefb_info - the ``filesystems`` subset reports ``storage_class``, the name of the file system's storage class (REST 2.17).
- purefb_info - the ``filesystems`` subset reports the ``display_name`` and ``resource_type`` of a filesystem copy's source.
- purefb_info - the ``filesystems`` subset reports the space of each file system, ``data_reduction`` included, under the names the bucket entries use.
- purefb_info - the ``fleet`` subset adds ``presets``, ``workloads``, ``tgroups`` and ``storage_class_members`` and more detail for each fleet member.
- purefb_info - the ``minimum`` subset reports ``network_access_policy``; the misspelt ``network_access_protocol`` key stays until 2.0.0.
- purefb_info - the ``network`` subset adds ``network_connectors``, ``network_connector_performance``, ``network_connector_settings`` and ``lldp_neighbors`` (REST 2.17, LLDP 2.20).
- purefb_info - the ``network`` subset reports ``rdma_enabled``.
- purefb_info - the ``performance`` subset adds SMB, per-operation NFS, S3 and HTTP, replication, per-file-system and per-bucket figures.
- purefb_info - the ``realms`` subset adds ``realm_connection_keys`` with the creation and expiry time of each realm connection key, never the key.
- purefb_info - the ``replication`` subset reports filesystem replica link transfers as ``fs_replica_transfers``, keyed by snapshot name and remote array.
- purefb_info - the ``servers`` subset reports ``local_directory_service`` for each server.
- purefb_inventory - add status details, MAC addresses, temperature sensor readings and a ``connectors`` dictionary.
- purefb_keytabs - add ``ad_account`` to name the Active Directory account that ``state=rotate`` rotates.
- purefb_keytabs - documentation describes the ``server::prefix`` and ``realm::server::prefix`` forms of a keytab prefix and name.
- purefb_local_ds - documentation states the ``realm::name`` form and the array's rule for ``domain``.
- purefb_messages - add ``flag`` and ``unflag`` to flag or dismiss alerts by name or ID.
- purefb_mgmt_auth_policy - documentation says that management authentication policies and their members are array-level objects.
- purefb_mgmt_role - documentation now states that API-client policies are fixed when the client is created.
- purefb_network - add ``egress-only`` (REST 2.19) and ``sts`` (REST 2.17) to the ``services`` choices.
- purefb_network - add ``rdma_enabled`` to control RDMA on data interfaces (REST 2.28).
- purefb_network - detach an interface from its server with ``attached_server: ""``.
- purefb_network - documentation and examples name an interface in a realm as ``realm::name`` and say that its subnet is first shared with the realm.
- purefb_ntp - add ``context`` to manage the NTP servers of another fleet member (REST 2.30).
- purefb_phonehome - add ``edge_management`` and ``edge_agent_update`` to opt in to or out of Pure1 Edge Services (REST 2.18).
- purefb_policy - ``policy_type=worm`` gains ``commit_mode``, ``autocommit_delay_on`` and ``autocommit_delay_period`` (REST 2.29), also for ``state=copy``.
- purefb_realm - add ``default_inbound_tls_policy`` to set or clear the default inbound TLS policy of a realm.
- purefb_realm - add ``default_object_server`` to set or clear the default object store server of a realm (REST 2.20).
- purefb_resource_access - documentation lists ``targets``, ``sso/oidc/idps`` and ``sso/saml2/idps`` among the resources that can be shared with a realm.
- purefb_s3acc - a new account takes the array's default for ``block_new_public_policies`` and ``block_public_access`` when the task omits them, instead of ``false``.
- purefb_s3acc - add ``account_exports`` to create an account without an export or exported on specific servers (REST 2.20); it applies on create only.
- purefb_s3acc_export - documentation describes exports of an account in a realm and has an example for one.
- purefb_s3user - ``s3user_info`` now also returns ``access_key_id``, the access key ID without the realm prefix that ``access_id`` carries for a user in a realm.
- purefb_saml - add ``services``, ``binding``, ``metadata_url_ca_certificate`` and ``metadata_url_ca_certificate_group`` (REST 2.17), ``sp_entity_id`` and ``trust_other_saml_sps_in_fleet`` (REST 2.24).
- purefb_saml - return ``prn`` and the resolved ``sp_entity_id``.
- purefb_server - add ``create_local_directory_service`` to create a local directory service together with the server (REST 2.24).
- purefb_snap - add ``detach_policies`` and ``detach_all_policies`` to turn a policy snapshot into a manual snapshot that retention no longer destroys.
- purefb_snap - add ``state=copy`` with ``target_fs`` to create a writable filesystem from a snapshot (REST 2.25); an existing filesystem is never overwritten.
- purefb_snmp_mgr - the ``test_response`` return value is now documented.
- purefb_timeout - add ``context`` to manage the GUI idle timeout of another fleet member (REST 2.30).
- purefb_tls_policy - documentation and one example name a policy in a realm, its certificates and its network interfaces as ``realm::name``.
- purefb_tz - add ``context`` to set the timezone of another fleet member (REST 2.30).
- purefb_user - add ``admin_type`` to create REST-only service accounts, which take no password or public key (REST 2.26).
- purefb_user - add ``authorization_model`` to fix the policies of a remote user on the array or return it to directory service authorization (REST 2.24).
- purefb_user - add ``management_access_policies`` to give a local user or service account its policies in place of ``role`` (REST 2.19).
- purefb_userquota - documentation describes the ``realm::name`` form of ``name`` for a file system in a realm, with an example.
- purefb_virtualhost - add ``hostname``, ``servers`` (the exact set of attached object store servers) and ``rename`` (REST 2.20).

Bugfixes
--------

- all modules - an administrator limited to a realm, who may not read the hardware list, can now log in, and a refused login fails with a clear message.
- purefb_ad - ``computer`` defaults to the account part of ``name``, without its server and realm.
- purefb_ad - ``state=test`` and ``state=rotate`` fail when the account does not exist.
- purefb_ad - a ``name`` or ``server`` with a comma, which the array reads as a list of names, is refused in every state before the array is contacted.
- purefb_ad - a join onto a missing server or without ``domain``, ``username`` and ``password`` is refused before it is sent, in check mode too.
- purefb_ad - a lookup the array refuses fails the task instead of being taken for a missing account.
- purefb_ad - an account on a named ``server``, or on a server in a realm, is addressed as ``server::name``, so it can be created and is found again.
- purefb_ad - an empty ``name`` is refused before any request.
- purefb_admin - a read of the Global Admin settings that the array refuses fails with the message of the array instead of a traceback.
- purefb_alert - ``state=test`` in check mode no longer sends the test email and returns an empty ``test_response``.
- purefb_alert - ``state=test`` now fails with the message of the array, instead of a traceback, when the array refuses or fails the test.
- purefb_alert - ``state=test`` of an address that is not a configured alert watcher fails without sending a test email instead of ending in a traceback.
- purefb_alert - an address in another letter case than the array stored now finds the alert watcher.
- purefb_apiclient - a lookup the array refuses fails the task instead of being taken for a missing API client.
- purefb_bucket - ``name`` and ``account`` must be in the same realm, and a task fails with nothing changed when the bucket belongs to another account.
- purefb_bucket - ``state=absent`` no longer checks ``quota``, which it does not use.
- purefb_bucket - ``state=absent`` now reports no change, with a message, instead of failing when the object store account does not exist.
- purefb_bucket - a ``name`` with a comma or ``*``, which the array reads as a list of names or a pattern, is refused before the array is contacted.
- purefb_bucket - a ``quota`` that is not ``0`` or a whole number followed by one unit letter fails instead of removing the quota of an existing bucket.
- purefb_bucket - a bucket created without ``quota`` or ``hard_limit`` takes the bucket defaults of its account, and ``quota`` ``0`` creates an unlimited bucket.
- purefb_bucket - a create the array refuses fails with the array's message instead of trying to destroy a bucket of that name.
- purefb_bucket - a public bucket in an account that blocks new public policies fails before the bucket is created, instead of leaving a bucket that is not public.
- purefb_bucket - a read the array refuses fails the task instead of being taken for a missing bucket or account.
- purefb_bucket_access - ``state=absent`` in check mode reports whether a rule or policy would be deleted.
- purefb_bucket_access - ``state=absent`` now reports no change, with a message, instead of failing when the bucket does not exist.
- purefb_bucket_access - a ``name`` with a comma or ``*``, which the array reads as a list of names or a pattern, is refused before the array is contacted.
- purefb_bucket_access - a bucket name in another letter case than the array stores no longer prevents a rule from being created or recognised.
- purefb_bucket_access - a read of the bucket, the policy or its rules that the array refuses fails the task instead of being taken for nothing to delete.
- purefb_bucket_access - a rule on a bucket in a realm (``realm::bucket``) is recognised once it exists instead of failing on every run.
- purefb_bucket_access - a rule that differs is replaced through a temporary copy, so a replacement the array refuses leaves the existing rule in place.
- purefb_bucket_access - rule ``actions`` are checked against the list the array publishes, so actions of newer Purity//FB releases are accepted.
- purefb_bucket_access - the examples name the module correctly, and a rule for all principals is documented as a public policy.
- purefb_bucket_replica - ``cascading`` has no default and is set only when the link is created; a different value on an existing link is a warning.
- purefb_bucket_replica - a ``credential`` or ``target`` in another letter case than the array stores is no longer a change on every run or reported as not connected.
- purefb_bucket_replica - a ``name`` or ``credential`` with a comma or ``*``, which the array reads as a list of names or a pattern, is refused.
- purefb_bucket_replica - a bucket and a remote credential that are not in the same realm are refused before anything is written, in check mode too.
- purefb_bucket_replica - a new replica link for a destroyed bucket is refused before anything is written, in check mode too.
- purefb_bucket_replica - a read the array refuses fails the task instead of being taken for a missing bucket, credential, target or link.
- purefb_bucket_replica - an unhealthy replica link accepts a pause and a rerun of its settings; only a resume or a credential change waits for a healthy link.
- purefb_bucket_replica - the failure of an update to an unhealthy link carries the link's status details.
- purefb_certgrp - a ``name`` with a comma or ``*``, which the array reads as a list of names or a pattern, is refused.
- purefb_certgrp - a certificate from another scope than the group is refused before any request, in check mode too.
- purefb_certgrp - a read of the certificate group that the array refuses fails the task instead of being taken for a group that does not exist.
- purefb_certgrp - certificate names are compared without regard to case or surrounding white space, so such a member is no longer a change on every run.
- purefb_certgrp - check mode fails for a new group named into a realm that does not exist, has been destroyed or is not open to the caller, as the real run does.
- purefb_certs - ``state=sign`` and ``state=export`` of a certificate that does not exist fail with a message, in check mode too.
- purefb_certs - a ``name`` with a comma or ``*`` is refused, and ``global`` is refused for ``state=absent`` whatever its letter case or surrounding white space.
- purefb_certs - a read of the certificate that the array refuses fails the task instead of being taken for a missing certificate.
- purefb_certs - check mode no longer reports a change for a certificate in a missing realm or a signing request from an ``external`` certificate.
- purefb_connect - ``state=absent`` without ``target_api`` now names the missing option when a connection that another array formed has to be identified.
- purefb_connect - ``state=present`` no longer creates a connection key on the target array in check mode.
- purefb_connect - a refused or failed read, login to the target array or connection key is reported with the message of the array instead of a traceback.
- purefb_connect - an update no longer reports a change on every run when the array lists the replication addresses of the connection in an unsorted order.
- purefb_connect - an update with ``context`` now reads the connection on the fleet member that is changed instead of on the array that received the request.
- purefb_connect - check mode now refuses a disconnect on the array that did not form the connection, as the real run does.
- purefb_dns - ``name`` and ``source`` are compared without regard to case, as the array does.
- purefb_dns - a ``name`` with a comma and a ``source`` with a comma or ``*`` are refused before any request, in check mode too.
- purefb_dns - a ``source`` the array does not return is reported as not existing or not visible, and any other read error with the message of the array.
- purefb_dns - a configuration in a realm without a ``source`` of that realm, or with the ``management`` service, is refused before any request.
- purefb_ds - ``nfs_server`` set to ``_array_server`` is recognised in any letter case.
- purefb_ds - ``state=absent`` in check mode reports changed only when there is something to clear, as the run does.
- purefb_ds - a directory service that does not exist, or that the user may not see, fails ``state=present`` and ``state=test`` instead of reporting ok.
- purefb_ds - a read or a test the array refuses is reported with the array's error instead of "does not exist" or a traceback.
- purefb_ds - an ``nfs_server`` with a comma, which the array reads as a list of names, is refused.
- purefb_dsrole - ``group`` and ``group_base`` are compared without regard to case, so an unchanged mapping no longer reports a change.
- purefb_dsrole - ``state=present`` now creates a built-in mapping that is missing from the array instead of failing.
- purefb_dsrole - a read of the mapping that the array refuses fails the task instead of being taken for a missing mapping.
- purefb_eula - a read of the EULA or a signature that the array refuses fails with the message of the array instead of a traceback.
- purefb_export - a ``name`` or ``rename`` with a realm prefix is refused before any request, as an export name is never realm-qualified.
- purefb_export - a ``server`` that does not exist fails the task, also on an array that answers the lookup with an empty list.
- purefb_export - a file system in a realm with a server outside that realm is refused before any request, in check mode too.
- purefb_export - a read the array refuses fails the task instead of being taken for an export or a server that does not exist.
- purefb_export - a rename of an export that does not exist now fails unless the file system already has an export with the new name, instead of reporting ok.
- purefb_export - an NFS export without ``export_policy`` fails with a clear message, in check mode as well, instead of asking the array for a policy named ``None``.
- purefb_export - an empty ``name``, ``filesystem`` or ``server`` and a comma or ``*`` in ``filesystem``, ``server`` or a policy name are refused.
- purefb_export - only the export of the named file system on the named server is changed or removed, also when a name holds an asterisk or a quote.
- purefb_export - the file system and the policies of a task are looked up first, so check mode fails for a missing one as the real run does.
- purefb_export - with ``state=present`` a policy of another realm than the export is refused before any request, in check mode as well.
- purefb_fleet - ``member_api`` is now ``no_log``, so the API token of the remote array no longer appears in task output or logs.
- purefb_fleet - ``rename`` finds the fleet of the array when ``name`` is omitted, and an array without a fleet fails with a clear message instead of a traceback.
- purefb_fleet - a refused or failed read of the fleets, the fleet members or the remote array and a failed login to the array at ``member_url`` are reported with the message of the array instead of a traceback.
- purefb_fleet - adding a member with ``member_url`` no longer creates a fleet key when the array is already a member of the fleet.
- purefb_fleet - check mode no longer deletes the fleet (``state=absent``) or creates a fleet key (``member_url``).
- purefb_fs - ``export_policy``, ``share_policy`` and ``client_policy`` are refused for a filesystem in a realm, where the array does not accept them.
- purefb_fs - ``promote=false`` demotes a writable filesystem and fails before anything is changed when ``discard_snaps`` is not set.
- purefb_fs - ``storage_class`` is compared by name, so a task that sets it no longer reports a change on every run, and it honours check mode.
- purefb_fs - a ``policy`` with a comma or ``*`` is refused before the array is contacted, in check mode too.
- purefb_fs - a create fails before anything is written, in check mode too, when the realm or ``policy`` does not exist or the policy is in another realm.
- purefb_fs - a destroyed filesystem is recovered before ``policy`` is attached or detached, so one task recovers the filesystem and changes its snapshot policy.
- purefb_fs - check mode no longer attaches or detaches the snapshot policy named by ``policy``.
- purefb_fs - with ``realm`` set a short ``name`` is resolved inside the realm for every state, and a ``name`` qualified with another realm is refused.
- purefb_fs_replica - a ``name``, ``target_array``, ``target_fs`` or ``policy`` with a comma or ``*``, and an empty ``name``, are refused.
- purefb_fs_replica - a ``target_array`` written in another letter case is matched as the array matches it instead of being reported as not connected.
- purefb_fs_replica - a read the array refuses fails the task instead of ending in a traceback or being taken for a missing file system, replica link or policy.
- purefb_fs_replica - check mode fails like the real run when ``target_array`` is not connected.
- purefb_fs_replica - the refusal of a target that is not a connected array says when no array connection is visible to the identity in use.
- purefb_fs_replica - with ``target_array`` set only the replica link to that array is changed or deleted, not the first link the array lists.
- purefb_groupquota - a ``gname`` that holds a single quote is found, so ``state=present`` is idempotent and ``state=absent`` deletes the quota.
- purefb_groupquota - a ``name`` with a comma or ``*``, which the array reads as a list of names or a pattern, is refused before any request.
- purefb_groupquota - a quota read that the array refuses fails the task instead of being taken for a group without a quota.
- purefb_hardware - ``enabled`` on a component without an identification LED no longer reports a change on every run; ``false`` warns and ``true`` fails.
- purefb_hardware - a component that does not exist or is not a connector fails the task before any change instead of silently doing nothing.
- purefb_info - ``keep_current_version_until`` of a lifecycle rule is rendered in UTC instead of the controller's time zone.
- purefb_info - ``source.location`` in the ``filesystems`` subset is no longer always null.
- purefb_info - ``worm_data_policies`` names the file systems of a WORM data policy in a realm as ``realm::filesystem``.
- purefb_info - reads the array refuses to the identity in use no longer end in a traceback; their entries are returned empty and one warning names them.
- purefb_info - the ``admins`` and ``config`` subsets no longer fail on an admin or directory service role mapping without a legacy role.
- purefb_info - the ``capacity`` subset no longer fails on arrays before REST 2.11, nor the ``accounts`` subset on REST 2.8 to 2.10.
- purefb_info - the ``file-system`` and ``object-store`` blocks of the ``capacity`` subset report their own figures instead of those of the whole array.
- purefb_info - the ``filesystems`` subset no longer ends in a traceback when a file system is eradicated while it is gathered.
- purefb_info - the policy counters of the default subset (``access_policies``, ``nfs_policies`` and the like) count their policies instead of always reporting 0.
- purefb_inventory - a hardware read that the array refuses fails with the message of the array instead of a traceback.
- purefb_keytabs - ``state=export`` and ``state=absent`` need only ``name``.
- purefb_keytabs - ``state=import`` fails before anything is sent, in check mode as well, when the prefix names a server that does not exist.
- purefb_keytabs - ``state=import`` is idempotent, in check mode as well, and uploads the file only when one of its entries is missing.
- purefb_keytabs - ``state=rotate`` no longer rotates the first Active Directory account the array lists; with several accounts ``ad_account`` must name one.
- purefb_keytabs - a keytab read the array refuses fails the task instead of being taken for an absent keytab.
- purefb_keytabs - a prefix on the default server (``_array_server::prefix``) addresses the keytabs of the plain prefix, and ``state=absent`` refuses a list of names.
- purefb_keytabs - an import leaves no copy of the keytab in the temporary directory, and an exported file is readable by its owner only.
- purefb_kmip - a ``name`` with a comma or ``*``, which the array reads as a list of names or a pattern, is refused.
- purefb_kmip - a read the array refuses fails the task instead of being taken for a KMIP object that does not exist.
- purefb_lag - ``state=absent`` of the preconfigured LAG ``uplink`` is refused also with white space around ``name``, and a comma in ``name`` is refused.
- purefb_lag - ``state=present`` with an empty ``ports`` list, no value or an empty entry is refused before the array is contacted.
- purefb_lag - a read of the LAGs that the array refuses fails the task instead of a traceback (``state=present``) or an unchanged result (``state=absent``).
- purefb_lifecycle - ``state=absent`` now reports no change, with a message, instead of failing when the bucket does not exist.
- purefb_lifecycle - a bucket name given in another letter case than the array stores no longer prevents a rule from being changed.
- purefb_lifecycle - a pattern for ``bucket``, a comma in ``bucket`` or ``name`` and a rule for a destroyed bucket are refused, in check mode as well.
- purefb_lifecycle - a read the array refuses fails the task instead of being taken for a missing bucket or a missing rule.
- purefb_lifecycle - a rule can be created with ``keep_current_for``, ``keep_current_until`` or ``abort_uploads_after`` alone.
- purefb_lifecycle - on an existing rule ``keep_current_until`` takes the place of ``keep_current_for``, and the reverse, instead of both being sent.
- purefb_local_ds - a ``name`` with a comma, which the array reads as a list of names, is refused before any request.
- purefb_local_ds - the examples use ``local_directory_service`` to attach to a server and a ``domain`` the array accepts.
- purefb_local_ds - the warning for a domain change on an attached local directory service no longer says that the change needs a detach.
- purefb_local_group - a group name with a realm prefix is refused; the realm is given in ``local_directory_service`` as ``realm::name``.
- purefb_local_group - a missing local directory service fails ``state=present`` in check mode as in a real run, and ``state=absent`` reports no change.
- purefb_local_group - a name with a comma, which the array reads as a list of names, is refused.
- purefb_local_group - a read the array refuses fails the task with the message of the array.
- purefb_local_group - a rename task that is run again carries on with the group found under the new name instead of creating the old name again.
- purefb_local_group - members in ``local_users`` are compared without regard to case, so a member named in another case is no longer a change.
- purefb_local_user - a name with a comma, which the array reads as a list of names, is refused before any request.
- purefb_local_user - a primary group change no longer fails when the user is not yet a member of the new group; the membership is added first.
- purefb_local_user - a rename task that is run again continues with the user found under the new name instead of failing or creating the old name again.
- purefb_local_user - the local directory service is read first, so a task that names one that does not exist fails in check mode as in the real run.
- purefb_local_user - user and group names are compared without regard to case, and a group the local directory service lacks fails before any write.
- purefb_mgmt_auth_policy - members are compared without regard to letter case, so a member is no longer attached again on every run and a duplicate is refused.
- purefb_mgmt_policy - a ``name`` with a comma or ``*``, which the array reads as a list of names or a pattern, is refused.
- purefb_mgmt_policy - a read the array refuses fails the task instead of being taken for a policy that does not exist or has no members.
- purefb_mgmt_policy - a rule for a realm that does not exist fails before any write, in check mode too, and a scope that is a list or holds ``*`` is refused.
- purefb_mgmt_policy - a rule whose role changes is modified in place and new rules are added before stale ones are removed, so no scope is left without a rule.
- purefb_mgmt_policy - an empty ``rules`` list on an array older than REST 2.26 is refused before any write, in check mode too.
- purefb_mgmt_role - ``object=ds_attach`` with ``context`` fails with a message instead of an exception, as role mappings have no fleet context.
- purefb_mgmt_role - a read of a role, an admin or a role mapping that the array refuses fails the task instead of being taken for a missing object.
- purefb_mgmt_role - a role name with a comma or ``*`` and a comma-separated list in ``admin`` or ``ds_role`` are refused.
- purefb_mgmt_role - a role that a policy rule still grants is no longer deleted when it is named in another letter case or the policy rules cannot be listed.
- purefb_network - ``services`` is applied to an existing interface when the task sets it, and an omitted value leaves the service unchanged.
- purefb_network - a ``data`` interface in a realm without a server, a server of another realm and a missing server or realm are refused before any request, in check mode too.
- purefb_network - a ``name`` with a comma or ``*``, which the array reads as a list of names or a pattern, is refused.
- purefb_network - a read the array refuses fails the task instead of being taken for an interface that does not exist.
- purefb_network - an ``attached_server`` named without its realm or in another letter case no longer reports a change on every run.
- purefb_network - an array-level ``data`` or ``sts`` interface without a server is attached to ``_array_server`` when ``services`` or an empty ``attached_server`` is given.
- purefb_network - an interface named in another letter case than the array holds is addressed by the name the array reports.
- purefb_phonehome - a read of the support settings or a Phone Home test that the array refuses fails with the message of the array instead of a traceback.
- purefb_pingtrace - documentation of ``source`` names what the array accepts, and the trace example uses options that exist.
- purefb_policy - SMB share policy rules are changed and deleted by id, which also works for an administrator whose access is limited to the realm of the policy.
- purefb_policy - WORM data policies are created ``unlocked`` when ``retention_lock`` is not set, as the array requires the lock state on creation.
- purefb_policy - ``actions`` of an access policy rule are checked against the list the array publishes, so actions of newer Purity//FB releases are accepted.
- purefb_policy - ``before_rule`` on an existing WORM data policy no longer fails with ``AttributeError`` (WORM policies have no rules).
- purefb_policy - ``replica_link`` on an existing snapshot policy no longer fails with an AttributeError.
- purefb_policy - a new SMB share or SMB client policy without ``principal`` or ``client`` fails before the policy is created, in check mode too.
- purefb_policy - a read the array refuses fails the task instead of being taken for a missing policy.
- purefb_policy - a realm on the ``name`` of an access policy is refused with a pointer to ``account``.
- purefb_policy - a rename keeps the realm of the policy, and a rename of a missing policy, onto an existing name or into another realm fails, in check mode too.
- purefb_policy - a rename of a snapshot policy, which no Purity//FB release allows, fails with a message that says so.
- purefb_policy - a snapshot policy and its ``filesystem`` and ``replica_link`` members must share a realm, and members are checked before the policy is created.
- purefb_policy - check mode no longer attaches or detaches the file systems and replica links of a snapshot policy.
- purefb_proxy - ``state=present`` without ``host`` and ``port`` is refused before the array is contacted instead of ending in a traceback.
- purefb_proxy - a read of the support settings that the array refuses fails with the message of the array instead of a traceback.
- purefb_ra - a read of the support settings or a Remote Assist test that the array refuses fails with the message of the array instead of a traceback.
- purefb_realm - ``rename`` is refused before any write, in check mode too, when the new name contains ``::``, is taken or differs only in letter case.
- purefb_realm - ``state=absent`` fails naming the resource accesses and management access policy rules that still refer to the realm, also in check mode.
- purefb_realm - a name with a comma, which the array reads as a list of names, is refused before any request.
- purefb_realm - a read the array refuses fails the task instead of being taken for a missing realm, and ``qos_policy`` below REST 2.20 fails naming the version.
- purefb_realm - a realm with a default inbound TLS policy is renamed by clearing the policy, renaming the realm and setting the policy again.
- purefb_realm - an empty ``qos_policy`` detaches the QoS policy, and ``state=absent`` detaches it before the destroy, which the array otherwise refuses.
- purefb_realm - names are compared without regard to letter case, as the array matches them, so another spelling no longer reports changed on every run.
- purefb_realm - options given with ``rename``, or on the run that recovers a destroyed realm, are applied in the same run instead of being dropped.
- purefb_remote_cred - ``state=absent`` now reports no change, with a message, instead of failing when the target does not exist.
- purefb_remote_cred - ``target`` is matched whatever its letter case, and a connected array given by its management address is addressed by its name.
- purefb_remote_cred - a ``name`` with a comma or ``*``, which the array reads as a list of names or a pattern, is refused.
- purefb_remote_cred - a read the array refuses fails the task instead of ending in a traceback or being taken for a credential that does not exist.
- purefb_remote_cred - the failure for a target that is not connected says that the target may not be visible to the user or shared with the realm.
- purefb_resource_access - a read of the resource accesses that the array refuses fails the task instead of being taken to mean that nothing is shared.
- purefb_resource_access - a realm name or the name of a shareable resource with a comma is refused before the array is contacted.
- purefb_resource_access - an existing resource access is found when ``resource_name`` differs from the name on the array only by case.
- purefb_resource_access - check mode reads the realm and the resource of a new share and fails, as the real run does, when the array does not hold one of them.
- purefb_resource_access - failure messages name the scope and the resource by type and name.
- purefb_s3_export_policy - a ``name`` or ``rename`` with a comma, which the array reads as a list of names, is refused.
- purefb_s3_export_policy - a read the array refuses fails the task instead of being taken for a missing policy or an empty rule list.
- purefb_s3_export_policy - a rename stays in the realm of ``name``, and a new name in another realm is refused before any change, in check mode too.
- purefb_s3_export_policy - a rename to a name that is taken or differs only in case is refused before the rules are changed.
- purefb_s3_export_policy - when ``name`` does not exist a policy with the new name in another realm is no longer modified, and ``state=absent`` no longer deletes the policy called ``rename``.
- purefb_s3acc - ``hard_limit`` or ``default_hard_limit`` without its quota on a new account fails before the account is created, in check mode too.
- purefb_s3acc - a read of the account, its users or its buckets that the array refuses fails the task instead of being taken for a missing account.
- purefb_s3acc - blanks around ``name`` are dropped, and an empty name or a comma-separated list of names is refused.
- purefb_s3acc - check mode fails like the real run for a missing realm, a refused quota or hard limit and the delete of an account that still has users or buckets.
- purefb_s3acc - quotas and hard limits are checked before an account is created, and a new account whose quotas the array still refuses is deleted again.
- purefb_s3acc_export - an account and a server that are not in the same realm are refused for every state, in check mode as well.
- purefb_s3acc_export - an export lookup the array refuses fails the task instead of being taken for a missing export.
- purefb_s3acc_export - blanks around a name are ignored.
- purefb_s3acc_export - check mode looks up the account, the server and the policy of an export and fails for one the array does not find, as a real run does.
- purefb_s3acc_export - only the export of the named account on the named server is changed or removed, also when a name holds an asterisk or a quote.
- purefb_s3acc_export - the failure for a ``py-pure-client`` that cannot be imported carries the import traceback.
- purefb_s3acc_export - the policy name is compared without regard to case, so another letter case is no longer a change on every run.
- purefb_s3acc_export - with ``state=present`` a policy of another realm than the export is refused before any request, in check mode as well.
- purefb_s3acc_export - with ``state=present`` an empty name and a name with a comma or ``*`` are refused before the export is looked up.
- purefb_s3user - ``state=absent`` and ``state=remove_key`` now report no change, with a message, instead of failing when the object store account does not exist.
- purefb_s3user - ``state=keystate`` and ``state=remove_key`` now refuse an access key that belongs to another user instead of disabling or deleting it.
- purefb_s3user - ``state=keystate`` now reports its change in check mode, requires ``key_name`` and fails when the user or the access key does not exist.
- purefb_s3user - a ``policy`` that does not exist or belongs to another account fails the task before the user is created, in check mode too.
- purefb_s3user - a comma or ``*`` in ``name``, ``account``, ``key_name``, ``imported_key`` or an entry of ``policy`` is refused before any object is read.
- purefb_s3user - a new user that imports an access key ID held by another user now fails before the user is created, in check mode too.
- purefb_s3user - a policy that the array refuses after the user was created now fails the task and removes the new user again instead of giving a warning.
- purefb_s3user - a read the array refuses fails the task instead of being taken for a missing object or ending in a traceback.
- purefb_s3user - an access key ID given without the realm prefix in ``key_name`` or ``imported_key`` is resolved in the realm of ``account``.
- purefb_saml - ``enabled``, ``sign_request`` and ``encrypt_asserts`` have no default, so a task that omits them no longer turns them off.
- purefb_saml - ``state=test`` fails with a message when the array refuses the test or the identity provider does not exist, instead of a traceback or ok.
- purefb_saml - ``x509_cert`` is the name of a certificate managed by ``purefb_certs`` and is sent and compared as a reference.
- purefb_saml - ``x509_cert``, ``signing_credential`` and ``decryption_credential`` in another letter case than the certificate are no longer a change.
- purefb_saml - a ``name`` with a comma or ``*``, which the array reads as a list of names or a pattern, is refused.
- purefb_saml - a read of the identity provider that the array refuses fails the task instead of being taken for a missing provider.
- purefb_saml - a realm-qualified ``name`` or certificate reference is refused before any request, in check mode too.
- purefb_server - ``directory_service`` is read-only on an existing server; a difference now fails the task instead of reporting a change on every run.
- purefb_server - a DNS configuration or local directory service named in another case than the array stores is no longer sent again on every run.
- purefb_server - a ``name`` with a comma, which the array reads as a list of names, is refused.
- purefb_server - a read of the server that the array refuses fails the task instead of being taken for a missing server.
- purefb_server - a server with an object store virtual host attached is not deleted; the message names the virtual hosts to detach or delete first.
- purefb_server - when the array refuses a DNS configuration or local directory service for a server in a realm, the message says what such a server can use.
- purefb_smtp - a read of the SMTP configuration that the array refuses fails with the message of the array instead of a traceback.
- purefb_snap - ``state=present`` on a missing or destroyed filesystem and ``state=restore`` on a missing one fail instead of reporting success.
- purefb_snap - ``state=restore`` without ``suffix`` works when ``name`` is written in another letter case than the filesystem has.
- purefb_snap - a ``name`` or ``suffix`` with a comma or ``*`` is refused, and blanks around ``name`` are ignored.
- purefb_snap - a read the array refuses fails the task instead of being taken to mean that the filesystem or snapshot does not exist.
- purefb_snmp_agent - a read of the SNMP agent that the array refuses fails with the message of the array instead of a fixed text.
- purefb_snmp_mgr - ``state=test`` no longer sends a test trap in check mode and returns an empty ``test_response`` there.
- purefb_snmp_mgr - a name that differs only in letter case from a stored SNMP manager now fails with the stored spelling, for every state and in check mode too.
- purefb_snmp_mgr - a read of the SNMP managers or a manager test that the array refuses fails with the message of the array instead of a traceback.
- purefb_subnet - a ``name`` of the form ``realm::name`` is refused before any request, so check mode no longer predicts a create that the array refuses.
- purefb_subnet - a ``name`` with a comma, which the array reads as a list of names, is refused.
- purefb_subnet - a read of the subnets or of the LAG that the array refuses fails the task instead of being taken for a missing object.
- purefb_subnet - an existing subnet named in another letter case is changed under the name the array holds instead of failing.
- purefb_subnet - the LAG is read only when a subnet is created, so a change or a delete no longer fails for an administrator limited to a realm.
- purefb_syslog - ``state=test`` for a syslog server that is not configured now fails instead of returning no result.
- purefb_syslog - ``state=test`` in check mode no longer sends the syslog test and returns an empty ``test_response``.
- purefb_syslog - a ``name`` with a comma, which the array reads as a list of names, is refused.
- purefb_syslog - a read of the syslog servers that the array refuses fails the task instead of being taken for a server that is not configured.
- purefb_syslog - the name of the server is matched without regard to case or surrounding white space, as the array matches it.
- purefb_target - a ``name`` with a comma or ``*``, which the array reads as a list of names or a pattern, is refused.
- purefb_target - a read of the targets or the network interfaces that the array refuses fails with the message of the array instead of a traceback.
- purefb_target - a replication network interface is required only to create a target, so an administrator limited to a realm can re-assert or delete one.
- purefb_target - an existing target is found whatever the letter case of ``name``.
- purefb_target - check mode fails like the real run for an address another target already has, and a realm-qualified ``name`` is refused in every state.
- purefb_tls_policy - a ``name`` with a comma or ``*``, which the array reads as a list of names or a pattern, is refused.
- purefb_tls_policy - a certificate outside the realm of the policy and a new policy in a missing or hidden realm are refused before any write, in check mode too.
- purefb_tls_policy - a certificate, certificate group or network interface in another letter case than the array stores is no longer a change on every run.
- purefb_tls_policy - a policy in a realm named in another letter case than the array stores can be created and given another certificate.
- purefb_tls_policy - a read the array refuses fails the task instead of being taken for a missing policy or a policy without interfaces.
- purefb_tls_policy - the failure of a create without ``appliance_certificate`` no longer advises ``global`` for a policy in a realm, which the array refuses.
- purefb_user - a ``role`` is accepted on a user that holds several or custom management access policies when it is one of them, instead of failing.
- purefb_user - a read of the admin that the array refuses fails the task instead of being taken for a missing user.
- purefb_user - a realm-qualified ``name`` is refused before the array is contacted, as user accounts are array-level objects.
- purefb_user - an API token create that the array still answered with "already created" right after the previous token was deleted is retried once.
- purefb_userpolicy - ``policy_list`` holds the policies of the user once each, also when nothing changed.
- purefb_userpolicy - ``state=absent`` now reports no change, with a message, instead of failing when the user or its account does not exist.
- purefb_userpolicy - a read the array refuses fails the task with the message of the array.
- purefb_userpolicy - an ``account``, a ``name`` or an entry of ``policy`` with a comma or ``*`` is refused before anything is read.
- purefb_userpolicy - check mode reports what a run changes instead of always unchanged, and a policy of another account is refused before any write.
- purefb_userpolicy - every policy is checked before the first write, so a policy the array cannot resolve fails the task with a message instead of a traceback.
- purefb_userquota - a ``name`` with a comma or ``*``, which the array reads as a list of names or a pattern, is refused before any request.
- purefb_userquota - a quota read that the array refuses fails the task instead of being taken for a user without a quota.
- purefb_virtualhost - a ``name`` with a comma or ``*``, which the array reads as a list of names or a pattern, is refused.
- purefb_virtualhost - a new virtual host is attached to the default object store server (REST 2.20), and the create is refused when there is none.
- purefb_virtualhost - a read the array refuses fails the task instead of being taken for an absent virtual host.
- purefb_virtualhost - a virtual host named in another letter case than the array stores is addressed by the name the array reports.
- purefb_virtualhost - the module no longer refuses a create once ten virtual hosts exist; the array decides how many it holds.

New Modules
-----------

- everpure.flashblade.purefb_audits - List FlashBlade audit trail records
- everpure.flashblade.purefb_bucket_lifecycle - Manage FlashBlade bucket lifecycle policy rules
- everpure.flashblade.purefb_eviction_policy - Manage FlashBlade data eviction policies
- everpure.flashblade.purefb_fs_junction - Manage FlashBlade file system junctions
- everpure.flashblade.purefb_fs_lock - List and clear FlashBlade file locks, file sessions and open files
- everpure.flashblade.purefb_legal_hold - Manage FlashBlade file legal holds
- everpure.flashblade.purefb_maintenance - Manage the FlashBlade maintenance window
- everpure.flashblade.purefb_object_role - Manage FlashBlade Object Store Roles
- everpure.flashblade.purefb_oidc - Manage FlashBlade OIDC identity providers
- everpure.flashblade.purefb_public_key - Manage FlashBlade public keys
- everpure.flashblade.purefb_quota_policy - Manage FlashBlade user and group quota policies
- everpure.flashblade.purefb_quota_settings - Manage FlashBlade user and group quota notification settings
- everpure.flashblade.purefb_realm_connection - Manage realm connections between Everpure FlashBlades
- everpure.flashblade.purefb_sessions - List FlashBlade management sessions
- everpure.flashblade.purefb_software - Manage Purity//FB software packages and upgrade checks
- everpure.flashblade.purefb_software_patch - Install Purity//FB software patches
- everpure.flashblade.purefb_ssh_ca_policy - Manage FlashBlade SSH Certificate Authority policies and their members
- everpure.flashblade.purefb_support_diagnostics - Run FlashBlade self-diagnostics and report the results
- everpure.flashblade.purefb_syslog_settings - Manage FlashBlade syslog server settings
- everpure.flashblade.purefb_telemetry_policy - Manage FlashBlade telemetry metrics policies
- everpure.flashblade.purefb_telemetry_target - Manage FlashBlade telemetry metrics targets
- everpure.flashblade.purefb_tgroup - Manage Fusion topology groups on Everpure FlashBlades

v1.29.0
=======

Minor Changes
-------------

- CI - The artifact job now fails on any symlink in the build, on unreleased fragments or test files being shipped, and when ``CHANGELOG.rst`` has no section for the version in ``galaxy.yml``. It also runs ansible-lint against the artifact, not only ansible-test sanity.
- CI - The certification workflow now also builds the collection and runs sanity against the built artifact, not only the source tree, and fails if a non user-facing file is shipped.
- README - Converted the badge block from unbalanced raw HTML to markdown image links, and reconciled the Available Modules list against the collection - it listed 64 of 66 modules, omitting ``purefb_admin`` and ``purefb_tz``.
- README - Fixed a typo in the CI badge organisation path, pointed the Release Notes section at the changelog shipped with the collection, dropped the redundant ``ansible-core`` requirement which is already declared by ``requires_ansible`` in ``meta/runtime.yml``, and changed the author line to a ``mailto:`` URL rather than a bare address used as a link target.
- README.rst - Replaced the repository-relative license link with a full URL, so that it resolves when the file is rendered outside the repository.
- collection - Added ``tests/config.yml`` declaring ``python_requires`` of ``>=3.9``, matching the Python version stated in the README. The 81 entries in ``tests/sanity/ignore-2.16.txt`` existed only to suppress the Python 2.7 compile and import tests one file at a time, so the ignore file is no longer needed and has been removed.
- collection - Added a ``build_ignore`` section to ``galaxy.yml`` so that the published tarball holds only user-facing content. ``settings.json``, ``.github``, ``pytest.ini``, ``.yamllint``, ``.gitignore``, ``.git-blame-ignore-revs``, ``changelogs/.plugin-cache.yaml``, ``README.rst`` and the empty ``.keep`` placeholders are no longer installed onto customer systems or pulled into execution environment images. ``changelogs/changelog.yaml`` still ships alongside the rendered ``CHANGELOG.rst``.
- collection - Added an ``.ansible-lint`` file setting the production profile, excluding only non-content directories, and adding ``no-log-password`` to the warning list.
- collection - Completed the rebranding from Pure Storage to Everpure. ``README.rst`` badge URLs, the ``.github/CONTRIBUTING.md`` title and issue link, and a copyright line in the ``purefb_tls_policy`` unit test all still referred to the previous identity.
- collection - Fixed the YAML indentation that ansible-lint reports on the built collection. These were suppressed while .yamllint shipped inside the tarball; it is development tooling and no longer ships, so the sequences in meta/runtime.yml and nine module documentation blocks are indented conformantly instead. A documentation formatting change only - every DOCUMENTATION, EXAMPLES and RETURN block parses to exactly the same content as before.
- collection - Removed the ``playbooks/roles`` symlink, stopped shipping ``tests/README.md`` which documents the excluded ``tests/unit`` directory, and narrowed the ``changelogs`` exclusion so that only ``changelog.yaml`` ships. A symlink is recorded in ``FILES.json`` as an ordinary directory with a null checksum, so nothing behind it is verified, and content scanners routinely skip symlinks.
- purefb_info - added ``smb_share_policies``, ``network_access_policies``, ``worm_data_policies``, ``tls_policies`` and ``s3_export_policies`` (with their rules or members) to the ``policies`` subset, ``object_store_virtual_hosts`` to ``buckets``, ``object_store_account_exports`` to ``accounts``, ``config.kmip`` to ``config``, and a new ``realms`` subset reporting ``realms`` and ``resource_accesses``; each is gated on the REST API version that introduced it.
- purefb_info - the ``default`` section reports the login ``banner`` so that purefb_banner changes can be read back and the previous text restored.
- purefb_remote_cred - new ``force`` option to re-send a secret under an unchanged access key ID, because the secret cannot be read back from the array.

Bugfixes
--------

- purefb_ad - an omitted ``join_ou`` no longer forces a change on every run; the OU-with-encryption guard now compares the lists.
- purefb_admin - omitted options leave the setting unchanged instead of resetting ``min_password`` to 1, crashing on ``lockout`` or reporting a change for ``max_login``.
- purefb_apiclient - hyphens are accepted in client names, the naming error names the API client, and a missing ``role`` at creation fails with a clear message.
- purefb_bucket - ``default_retention``, ``retention_mode``, ``object_lock_enabled`` and ``freeze_locked_objects`` are applied to existing buckets idempotently instead of being ignored; fixed a ``TypeError`` when updating a bucket that has a default retention without passing ``default_retention``. ``hard_limit=false`` is honoured on create and update.
- purefb_bucket - a bucket created without public-access options no longer gets ``block_public_access`` and ``block_new_public_policies`` forced to false or a world-readable ``default`` access policy rule; array defaults are kept and only requested settings are applied.
- purefb_bucket - eradication config changes were sent in the wrong request field; ``eradication_mode`` is now applied on create and update. ``eradication_delay`` and ``manual_eradication`` are read-only on a bucket at every REST API version (the array rejects them with "Invalid body parameter") and are inherited from the array-wide eradication config, so the module now fails early with a message naming where they are set instead of sending them. Destroy and eradicate failures fail the task instead of only warning. Documented that ``freeze_locked_objects=true`` cannot be combined with ``versioning=enabled`` and that ``default_retention`` is in days.
- purefb_bucket_access - ``effect=deny`` is rejected with an error because the FlashBlade REST API only supports ``allow`` and silently stored such rules as ``allow``. Changing an existing access or CORS rule in place is applied (the rule is replaced) instead of reporting no change, and deleting a CORS rule by name no longer has its existence check inverted. After creating or replacing a rule the module compares what the array stored with the request and fails, naming the stored rule, when the array kept something else (for example an action other than ``s3:GetObject``); previously such a rule was replaced again on every run.
- purefb_bucket_replica - modifying a replica link without ``target`` no longer raises ``TypeError``; creating a link without ``credential`` fails with a clear message.
- purefb_certgrp - fixed the ``status_code`` typo that broke every group creation, corrected the certificate add/remove calls to the ``certificate_groups_certificates`` endpoints, and made adding and removing certificates idempotent.
- purefb_certs - ``state=present`` on an existing certificate compares the requested attributes with the certificate on the array and only re-issues it when something differs or ``generate`` is true; ``key_size`` and ``key_algorithm`` are only sent together with ``generate_new_key``. ``key_algorithm`` is honoured at creation and the CSR file is written in one piece.
- purefb_connect - ``state=absent`` no longer crashes with ``TypeError`` (the SDK item iterator was indexed directly), so an array connection can be removed again.
- purefb_connect - fixed a ``NameError`` when setting a throttle on an unthrottled connection; the bandwidth range check now rejects out-of-range values.
- purefb_dns - updating a DNS configuration without ``source`` no longer sends an empty source reference.
- purefb_ds - ``state=present`` no longer crashes for an LDAP-based nfs service, ``enable=false`` is applied, ``force_bind_password`` without a ``bind_password`` is a no-op, ``bind_password`` is no longer mandatory alongside ``uri``, and ``state=test`` with ``nfs_server`` works.
- purefb_dsrole - ``state=absent`` no longer reports a change for a role with no group mapping.
- purefb_export - fixed a ``NameError`` when creating an export in check mode.
- purefb_fleet - adding a member fails with a clear message when only one of ``member_url`` and ``member_api`` is supplied instead of crashing.
- purefb_fs - ``hard_limit``, ``fastremove`` and ``snapshot`` are now applied when modifying an existing filesystem and are idempotent in both directions. ``smb``, ``http``, ``snapshot``, ``fastremove``, ``hard_limit`` and ``safeguard_acls`` no longer carry a default, so an omitted flag leaves the filesystem alone and an explicit ``false`` turns the setting off.
- purefb_fs - ``policy_state=absent`` is idempotent; detaching a policy that is not attached no longer fails on the second run. ``group_ownership`` and ``storage_class`` are applied at creation for filesystems without SMB, and eradicating a realm filesystem uses the qualified name.
- purefb_fs_replica - the module now uses the py-pure-client API (it failed on every run); ``state=absent`` with ``policy`` removes the policy and without ``policy`` deletes the link.
- purefb_hardware - fixed an ``UnboundLocalError`` when a connector is named without ``speed``, and omitted ``enabled`` or ``ports`` no longer report a change.
- purefb_info - Fixed a traceback when gathering the ``lags`` or ``subnets`` subsets, or ``all``, on a FlashBlade running in Layer 3 (BGP) mode, where the link aggregation groups endpoint returns an error and the data subnets have no LAG. The ``lag`` subset is now empty and such subnets report a null ``lag``.
- purefb_info - The ``drives`` and ``servers`` subsets now apply their API-version check when requested explicitly, not only as part of ``all``.
- purefb_info - ``gather_subset=fleet`` now returns the ``fleet`` section; previously the data was only produced as part of the ``policies`` subset.
- purefb_info - ``gather_subset=policies`` (and ``all``) no longer crashes with ``AttributeError`` when any bucket has a CORS policy; CORS policies report their rules.
- purefb_info - ``gather_subset=replication`` (and ``all``) no longer crashes with ``AttributeError`` when a filesystem replica link exists; the link status detail is read from the SDK's ``status_details`` attribute.
- purefb_info - ``network.<interface>.server`` and ``.subnet`` were always null; ``server`` now reports the attached server and a new ``attached_servers`` list is included. ``config.dns.<name>.source`` and the certificate ``certificate_type`` and ``intermediate_certificate`` values were always null due to misspelt attribute reads.
- purefb_info - ``share_policies`` actually contains SMB client policies; it is kept and also available as ``smb_client_policies``, with real SMB share policies under ``smb_share_policies``. ``multi_protocol.safeguard_acls`` is added alongside the misspelt ``safegaurd_acls`` key.
- purefb_keytabs - ``state=export`` reports no change; ``state=rotate`` fails cleanly when no AD account exists.
- purefb_lag - LAG creation no longer fails with an ``AttributeError`` whenever an existing LAG has ports, the in-use check tests every requested port, debug warnings are gone, and fully qualified ``CHx.FMy.ETHz`` port names are accepted.
- purefb_mgmt_policy - policies can be created with ``rules`` on REST API 2.19 to 2.25 (Purity//FB 4.6), where the rule list travels inline with the policy; the ``management`` policy is treated as built-in. Comparing the inline rule list no longer raises ``AttributeError`` for a rule whose role or scope reference is null.
- purefb_ntp - ``state=absent`` no longer reports a change when no NTP servers are configured.
- purefb_password_policy - ``min_character_groups`` and ``min_characters_per_group`` can be cleared with 0 and compare idempotently when disabled.
- purefb_policy - ``anonuid`` and ``anongid`` are integer options and are sent in the form the array accepts (strings up to REST 2.21, integers from 2.22); NFS export rules that set them no longer fail SDK validation or the array's "invalid value for anonuid" check. Object store access rule ``effect`` changes now reach the array (the SDK response model dropped ``effect`` from the PATCH body), and SMB share rules are addressed by principal within the policy with a PATCH body limited to the changed permissions; ``before_rule`` is rejected for share policies.
- purefb_policy - ``enabled`` now works for existing snapshot policies, a snapshot rule is only added when no existing rule matches, and a rule can be added to an empty policy. ``rename`` of a snapshot policy is verified after the PATCH and fails with a clear message where Purity//FB ignores it (REST 2.21 has no snapshot policy rename) instead of reporting a change every run.
- purefb_policy - ``policy_type=network`` failed on every array that is a member of a fleet with ``TypeError ... unexpected keyword argument 'context_names'``, including ``state=absent`` on a policy that does not exist. The network-access-policies endpoints take no fleet context, so the context defaulted for fleet members is no longer sent to them.
- purefb_policy - ``policy_type=network`` no longer raises ``AttributeError``; the module reports that network access policies cannot be created or deleted by the REST API and manages the rules of the existing policy, with interfaces compared order-insensitively and no fleet context sent.
- purefb_policy - ``state=copy`` copies snapshot, NFS, SMB and WORM policies (settings plus rules) to ``target`` and fails clearly where a copy is impossible instead of silently doing nothing; copied object store access rules keep their ``effect``.
- purefb_policy - a repeated ``state=present`` on an SMB share policy rule no longer crashes with ``TypeError``; permissions are compared as strings and ``""`` clears a permission idempotently. Share permissions are compared as the array stores them (a single effect over the ladder ``read`` < ``change`` < ``full_control``), so ``full_control=deny`` next to ``read``/``change`` ``allow`` is "not granted" and repeating the creation task is a no-op instead of turning the rule into deny-all. Deleting an SMB share principal rule that is already gone no longer raises ``IndexError``.
- purefb_policy - an update to an NFS export rule that left ``security`` unset sent the stored list back sorted, which can reorder a client's ``sec=`` preference. The stored order is now kept.
- purefb_policy - changing ``effect`` on an existing object store access policy rule is applied, and rule lists are compared order-insensitively.
- purefb_policy - rule fields not set in a task (``permission``, ``access``, ``atime``, ``fileid_32bit``, ``secure``, ``security``, ``smb_encryption``, ``effect``) keep their current value on update; defaults apply only when a rule is created. Renaming a WORM data policy no longer raises ``AttributeError``.
- purefb_policy - updating an NFS export rule that has ``anonuid`` or ``anongid`` failed with ``invalid value for anonuid``, even for a change that only touched another field such as ``atime``. The array accepts the ids as integers on create but only as strings on update, so an update now sends them as strings on every REST version.
- purefb_proxy, purefb_eula - check mode reports whether the setting would change.
- purefb_realm - ``without_default_access_list`` now defaults to ``true`` because Purity//FB requires it for realm creation; the failure message explains this when ``false`` is rejected. Fixed ``rename`` (``AttributeError`` on ``patch_realm``) and a crash in the QoS policy update for realms without a QoS policy; repeating a completed rename is a no-op.
- purefb_remote_cred - updating an existing credential is idempotent; the array is only patched when the access key ID differs or the new ``force`` option is set.
- purefb_resource_access - documentation lists the resource types a realm scope accepts (``subnets``, ``dns``) instead of the rejected ``policies/nfs`` example.
- purefb_s3_export_policy, purefb_s3acc_export - no longer send a fleet context on arrays that are not in a fleet ("Cannot find array in fleet"); rename is idempotent and rules are reconciled before a rename.
- purefb_s3acc - fixed the user-existence check on delete (stray apostrophe in the user glob).
- purefb_s3user - Added an explicit ``no_log=False`` to the ``access_key`` and ``enable_key`` parameters. Both are switches rather than credentials, but ``validate-modules`` treats any option whose name ends in ``key`` as a potential secret and raises ``no-log-needed`` unless it is marked. Their neighbours ``imported_key`` and ``key_name`` were already marked.
- purefb_s3user - an ``imported_key`` that already exists is no longer re-imported on every run; a rejected key import during user creation now fails the task with the array's error instead of silently deleting the new user and reporting ``changed``; invalid entries in ``policy`` no longer cause the following policy to be skipped; documentation no longer claims that ``pure:policy/full-access`` is added when ``policy`` is omitted.
- purefb_saml - the signing credential is sent as the signing credential on update; ``state=test`` reports no change.
- purefb_smtp - ``encryption=""`` is idempotent against an array with no encryption mode, and ``host=""`` now clears the relay host.
- purefb_snap - ``state=absent`` on an already destroyed snapshot no longer eradicates it unless ``eradicate=true`` is set. ``state=restore`` honours ``suffix``; without one the latest snapshot is used (fixed a crash when sorting snapshots). Fixed the inverted ``target`` connection check.
- purefb_snmp_agent, purefb_snmp_mgr - comparison is limited to the readable attributes of the selected SNMP version, so v2c and v3 updates are idempotent; the v2c community string and the v3 passphrases, which the array returns masked, are sent only when the version or another setting changes, and an omitted parameter keeps the current value. Passphrase length validation now works and a failed manager lookup fails cleanly instead of raising ``IndexError``.
- purefb_subnet - ``mtu`` and ``vlan`` no longer default on modification, so an omitted value leaves the subnet alone and a VLAN ID of 0 can be set; creation still defaults to 1500 and 0.
- purefb_syslog - ``state=test`` reports ``changed=false`` and returns only the results for the named server.
- purefb_target - changing a target address uses ``patch_targets`` instead of a removed 1.x SDK attribute.
- purefb_tls_policy - documented that ``appliance_certificate`` is required at creation and that ``client_certificates_required`` needs ``verify_client_certificate_trust``; creation without an appliance certificate fails early with a clear message.
- purefb_tz - fixed the ``HAS_PYTZ`` typo that hid a missing pytz.
- purefb_user - ``api=true`` no longer fails on a user without an existing token, the default ``timeout`` of ``0`` creates a non-expiring token instead of raising ``Invalid time format``, setting ``public_key`` at creation no longer calls a non-existent SDK method, ``state=absent`` on a missing local user is a no-op, ``clear_lock`` unlocks the user, and an omitted ``role`` no longer demotes an existing user to ``readonly``.
- purefb_user - ``public_key`` is documented and validated as an OpenSSH ``authorized_keys`` entry (``ssh-rsa``/``ssh-ed25519``, at most two, one per line); a PEM block is rejected with a clear message instead of the array's "At most 2 public keys can be uploaded for a user". Keys are compared by type and key material so re-applying the same key (or a different comment) is not a change, ``public_key=""`` only clears a key that is set, and a key the array masks as ``****`` is treated as present.
- purefb_userpolicy - ``state=show`` reports ``changed=false``; array-wide show without ``account`` and ``name`` no longer raises ``TypeError``.
- purefb_userquota, purefb_groupquota - uid/gid ``0`` is accepted; one of uid/uname (gid/gname) is now required instead of crashing when both are omitted.
- purefb_virtualhost - deleting a virtual host, or re-asserting an existing one, is no longer blocked once 10 hosts exist; hitting the cap on add is now an error.

v1.28.0
=======

Major Changes
-------------

- This collection has been renamed from purestorage.flashblade to everpure.flashblade. The purestorage.flashblade namespace is now a redirect-only deprecation stub.

Minor Changes
-------------

- purefb_ad - Migrate REST API version checks to get_rest_api_version and LooseVersion comparisons
- purefb_admin - Migrate REST API version checks to get_rest_api_version and LooseVersion comparisons
- purefb_bucket - Migrate REST API version checks to get_rest_api_version and LooseVersion comparisons
- purefb_bucket - The ``versioning`` parameter no longer defaults to ``absent``. Omitting it now leaves the bucket's versioning state unchanged. Set ``versioning`` to ``absent`` explicitly to suspend versioning on a bucket.
- purefb_bucket_access - Migrate REST API version checks to get_rest_api_version and LooseVersion comparisons
- purefb_bucket_replica - Migrate REST API version checks to get_rest_api_version and LooseVersion comparisons
- purefb_certs - Migrate REST API version checks to get_rest_api_version and LooseVersion comparisons
- purefb_connect - Migrate REST API version checks to get_rest_api_version and LooseVersion comparisons
- purefb_dns - Migrate REST API version checks to get_rest_api_version and LooseVersion comparisons
- purefb_ds - Migrate REST API version checks to get_rest_api_version and LooseVersion comparisons
- purefb_export - Add examples documenting the migration path from ``purefb_fs``'s ``export_policy``, ``share_policy`` and ``client_policy`` parameters
- purefb_export - Migrate REST API version checks to get_rest_api_version and LooseVersion comparisons
- purefb_export - Warn when creating an export at a (name, filesystem, server) address where an export of the other protocol already exists; almost always a mistyped ``type:`` parameter
- purefb_export - Warn when the filesystem still carries a legacy ``nfs.export_policy``, ``smb.share_policy`` or ``smb.client_policy``. For SMB the check fires even without the matching field
- purefb_fs - Migrate REST API version checks to get_rest_api_version and LooseVersion comparisons
- purefb_fs_replica - Migrate REST API version checks to get_rest_api_version and LooseVersion comparisons
- purefb_groupquota - Migrate REST API version checks to get_rest_api_version and LooseVersion comparisons
- purefb_hardware - Migrate REST API version checks to get_rest_api_version and LooseVersion comparisons
- purefb_info - Add ``password_policies`` section to the ``policies`` subset reporting the management password policy with durations in seconds (REST 2.16 and higher)
- purefb_info - Add per-filesystem ``file_system_exports`` list under ``filesystems`` and a top-level ``file_system_exports`` view; use instead of the legacy filesystem-level policy keys
- purefb_info - Migrate REST API version checks to get_rest_api_version and LooseVersion comparisons
- purefb_inventory - Migrate REST API version checks to get_rest_api_version and LooseVersion comparisons
- purefb_kmip - Add ``ca_certificate_group`` to reference a certificate group rather than a single certificate.
- purefb_kmip - Only the settings that differ are now sent on update, so an unrelated change no longer resends the CA reference.
- purefb_lifecycle - Migrate REST API version checks to get_rest_api_version and LooseVersion comparisons
- purefb_pingtrace - Migrate REST API version checks to get_rest_api_version and LooseVersion comparisons
- purefb_policy - Migrate REST API version checks to get_rest_api_version and LooseVersion comparisons
- purefb_ra - Migrate REST API version checks to get_rest_api_version and LooseVersion comparisons
- purefb_remote_cred - Migrate REST API version checks to get_rest_api_version and LooseVersion comparisons
- purefb_s3acc - Migrate REST API version checks to get_rest_api_version and LooseVersion comparisons
- purefb_s3user - Migrate REST API version checks to get_rest_api_version and LooseVersion comparisons
- purefb_saml - Migrate REST API version checks to get_rest_api_version and LooseVersion comparisons
- purefb_server - Add ``local_directory_service`` option to manage the server's local directory service reference on both create and update. Requires REST API 2.24 or higher.
- purefb_server - Switch REST API version gating from membership-style ``not in api_version`` to the standard ``LooseVersion`` comparison used by the rest of the collection.
- purefb_smtp - Migrate REST API version checks to get_rest_api_version and LooseVersion comparisons
- purefb_snap - Migrate REST API version checks to get_rest_api_version and LooseVersion comparisons
- purefb_syslog - Migrate REST API version checks to get_rest_api_version and LooseVersion comparisons
- purefb_user - Migrate REST API version checks to get_rest_api_version and LooseVersion comparisons
- purefb_userpolicy - Migrate REST API version checks to get_rest_api_version and LooseVersion comparisons
- purefb_userquota - Migrate REST API version checks to get_rest_api_version and LooseVersion comparisons
- purefb_virtualhost - Migrate REST API version checks to get_rest_api_version and LooseVersion comparisons

Deprecated Features
-------------------

- purefb_fs - Deprecate ``client_policy`` in favour of ``purefb_export`` (uses File System Exports); Purity//FB marks the underlying ``smb.client_policy`` as deprecated. Removed in 2.0.0
- purefb_fs - Deprecate ``export_policy`` in favour of ``purefb_export`` (uses File System Exports); Purity//FB marks the underlying ``nfs.export_policy`` as deprecated. Removed in 2.0.0
- purefb_fs - Deprecate ``share_policy`` in favour of ``purefb_export`` (uses File System Exports); Purity//FB marks the underlying ``smb.share_policy`` as deprecated. Removed in 2.0.0
- purefb_info - Deprecate ``filesystems`` subset keys ``nfs_rules``, ``export_policy``, ``smb_client_policy`` and ``smb_share_policy``; use ``file_system_exports`` instead. Removed in 2.0.0

Bugfixes
--------

- purefb_bucket - Fixed a task that does not specify ``versioning`` silently suspending versioning on an existing versioned bucket, because the parameter defaulted to ``absent``.
- purefb_bucket - Fixed idempotency error when ``versioning`` is ``absent`` and the bucket's versioning is already ``suspended``. The module sent the literal string ``absent`` to the API, which rejected it with "Versioning can only be set to 'enabled' or 'suspended'".
- purefb_info - Fix AttributeError in `policies` subset when any policy exists; `snapshot_policies` now reports snapshot policies with rules and `policies` reports a cross-type policy summary
- purefb_info - Fix AttributeError in `snapshot_policies` subset when a policy has no rules, or when an older py-pure-client returns a policy object without a `rules` attribute
- purefb_info - Fix default subset version gating so encryption, network access protocol and remote assist duration details are reported when the array supports them
- purefb_info - Fixed the ``arrays`` subset raising ``AttributeError`` on any array with a replication connection. The loop variable was rebound to the remote array name before every field was read from it, so ``gather_subset=all`` failed too.
- purefb_info - Fixed the ``policies`` subset raising ``AttributeError`` when a bucket access policy exists. ``BucketAccessPolicy`` has no ``description`` field, unlike the object store access policy reported alongside it; the key is now reported as null.
- purefb_info - The ``default`` subset's ``api_versions`` value now reports the highest REST API version the array supports, rather than the lowest. It previously read the first entry of the supported-versions list.
- purefb_kmip - Fixed ``state=test`` reporting ``changed=true`` for what is a read-only connectivity check.
- purefb_kmip - Fixed the 3000 character limit being applied to ``certificate``, a name, rather than to the certificate text it was documented against.
- purefb_kmip - Fixed the module being entirely non-functional. ``ca_certificate`` was sent as certificate text where the API expects a reference to a certificate already on the array, raising ``ValidationError``; ``certificate`` was sent as a field that does not exist on any REST version, so it was silently discarded; and reading it back raised ``AttributeError``, so updates could not complete at all.
- purefb_network - Added ``attached_server`` parameter so a network interface can be attached to a specific server rather than always landing on the default server, and so an existing interface can be moved to another server. Requires REST API 2.16 or higher.
- purefb_realm - Pass the new optional ``without_default_access_list`` parameter (default false) to post_realms, as required by py-pure-client when creating a realm
- purefb_server - Correct the ``directory_service`` update path which wrote to ``Server.dns`` instead of ``Server.directory_services`` and could silently replace the DNS list.
- purefb_server - Fix ``ValidationError`` on ``state=present`` when ``dns`` or ``directory_service`` is set — the update path passed the whole list to ``Reference(name=...)`` instead of iterating.
- purefb_server - Fixed ``dns`` and ``directory_service`` updates being applied to the array even when running in check mode.
- purefb_server - When a server existed and it should update the existing server. This will use the dns variable from the loop instead of referencing it.
- purefb_userpolicy - Fix adding a policy to an existing user silently failing to persist on REST 2.17+ while still reporting changed, due to a stray second non-context POST

New Modules
-----------

- everpure.flashblade.purefb_local_ds - Manage FlashBlade Local Directory Services
- everpure.flashblade.purefb_local_group - Manage FlashBlade Local Directory Service groups
- everpure.flashblade.purefb_local_user - Manage FlashBlade Local Directory Service users
- everpure.flashblade.purefb_mgmt_auth_policy - Manage FlashBlade Management Authentication Policies and their members
- everpure.flashblade.purefb_mgmt_policy - Manage FlashBlade Management Access Policies and their rules
- everpure.flashblade.purefb_mgmt_role - Manage FlashBlade custom management roles, permissions, and policy attachment
- everpure.flashblade.purefb_password_policy - Manage the FlashBlade management password policy
- everpure.flashblade.purefb_resource_access - Manage Resource Access on Everpure FlashBlades
- everpure.flashblade.purefb_tls_policy - Manage FlashBlade TLS policies

v1.27.0
=======

Minor Changes
-------------

- purefb - Add ``get_rest_api_version`` helper that returns the highest REST API version supported by the FlashBlade as a string, mirroring FlashArray's ``array.get_rest_version()``.
- purefb_fleet - Use the highest supported REST version when comparing against the minimum required API version.
- purefb_realm - Use the highest supported REST version when comparing against the minimum required API version.
- purefb_s3_export_policy - Use the highest supported REST version when comparing against the minimum required API version.
- purefb_s3acc_export - Use the highest supported REST version when comparing against the minimum required API version.

Bugfixes
--------

- purefb_dns - Fix incorrect ``DnsPatch`` class reference (now ``DnsPost``) that made the module wrongly report py-pure-client as not installed
- purefb_policy - Fixed a regression where updating an existing NFS export, SMB share, SMB client or network access policy rule failed with a pydantic ``str type expected`` error.
- purefb_policy - Rule updates now send the original string values to the API rather than the sorted values used only for the idempotency comparison.
- purefb_realm - Fixed incorrect documentation for ``purefb_realm`` module that was causing confusion about the required parameters. Changed from fa_url to fb_url
- purefb_remote_cred - Fix reference to non-existent ``ObjectStoreRemoteCredentialsPatch`` class in py-pure-client, which caused the module to incorrectly report that the SDK was not installed

v1.26.0
=======

Minor Changes
-------------

- purefb - Add API-client token authentication as an alternative to ``api_token``, via a pre-signed ``id_token`` or a ``private_key_file`` (with ``client_id``, ``key_id``, ``issuer``, ``username``).

Deprecated Features
-------------------

- purefb_fs - The ``nfs_rules`` parameter is deprecated in favour of ``export_policy`` and will be removed in 2.0.0. A deprecation notice is emitted when it is used.

Bugfixes
--------

- purefb_bucket - Default context to the local array name to avoid errors from an empty context_names on newer Purity//FB releases
- purefb_bucket - Only send context_names when a context is set, and only default it for fleet members, fixing "not in a fleet" errors on standalone arrays
- purefb_bucket - Stop sending context_names when destroying a bucket without a context, which leaked an empty/invalid fleet context
- purefb_bucket_access - Default context to the local array name to avoid errors from an empty context_names on newer Purity//FB releases
- purefb_bucket_access - Only send context_names when a context is set, and only default it for fleet members, fixing "not in a fleet" errors on standalone arrays
- purefb_bucket_replica - Allow a replica link to be removed when its local bucket no longer exists (https://github.com/Everpure-Ansible/FlashBlade-Collection/issues/545)
- purefb_bucket_replica - Default context to the local array name to avoid errors from an empty context_names on newer Purity//FB releases
- purefb_bucket_replica - Only send context_names when a context is set, and only default it for fleet members, fixing "not in a fleet" errors on standalone arrays
- purefb_connect - Default context to the local array name to avoid errors from an empty context_names on newer Purity//FB releases
- purefb_connect - Only send context_names when a context is set, and only default it for fleet members, fixing "not in a fleet" errors on standalone arrays
- purefb_export - Default context to the local array name to avoid errors from an empty context_names on newer Purity//FB releases
- purefb_export - Only send context_names when a context is set, and only default it for fleet members, fixing "not in a fleet" errors on standalone arrays
- purefb_fs - Default context to the local array name to avoid errors from an empty context_names on newer Purity//FB releases
- purefb_fs - Fixed ``not in a fleet`` errors on standalone arrays by only sending ``context_names`` when a context is set, and only defaulting the context for arrays that are fleet members.
- purefb_fs - Restore the ``nfs_rules`` parameter, silently ignored since v1.25.0. Inline NFS export rules are applied again on create and update for non-realm filesystems.
- purefb_groupquota - Default context to the local array name to avoid errors from an empty context_names on newer Purity//FB releases
- purefb_groupquota - Only send context_names when a context is set, and only default it for fleet members, fixing "not in a fleet" errors on standalone arrays
- purefb_info - Fix AttributeError where the policy loop variable was overwritten with `policy.name`, breaking `gather_subset=policies` (#547)
- purefb_lifecycle - Default context to the local array name to avoid errors from an empty context_names on newer Purity//FB releases
- purefb_lifecycle - Only send context_names when a context is set, and only default it for fleet members, fixing "not in a fleet" errors on standalone arrays
- purefb_policy - Create a policy rule when the client lookup returns no match or an error, fixing failures adding the first rule for a client while keeping the task idempotent
- purefb_policy - Fixed NFS export policy rules not updating when only the ``access`` value (e.g. root-squash to no-squash) changed; ``access`` was missing from the idempotency comparison.
- purefb_policy - Fixed an object store access policy rule update referencing a non-existent key when preserving existing source IPs.
- purefb_policy - Fixed policy rule updates (NFS export, SMB share, SMB client, network access) resetting unspecified fields to null; patches now use merged values so omitted fields are kept.
- purefb_policy - Fixed snapshot policy updates dropping the ``at`` time and timezone (reverting to an interval-only rule) when ``every`` or ``keep_for`` were changed without re-specifying ``at``.
- purefb_policy - Only send context_names when a context is set, and only default it for fleet members, avoiding empty-context errors and "not in a fleet" errors on standalone arrays
- purefb_remote_cred - Default context to the local array name to avoid errors from an empty context_names on newer Purity//FB releases
- purefb_remote_cred - Only send context_names when a context is set, and only default it for fleet members, fixing "not in a fleet" errors on standalone arrays
- purefb_s3acc - Default context to the local array name to avoid errors from an empty context_names on newer Purity//FB releases
- purefb_s3acc - Only send context_names when a context is set, and only default it for fleet members, fixing "not in a fleet" errors on standalone arrays
- purefb_s3user - Default context to the local array name to avoid errors from an empty context_names on newer Purity//FB releases
- purefb_s3user - Only send context_names when a context is set, and only default it for fleet members, fixing "not in a fleet" errors on standalone arrays
- purefb_snap - Default context to the local array name to avoid errors from an empty context_names on newer Purity//FB releases
- purefb_snap - Only send context_names when a context is set, and only default it for fleet members, fixing "not in a fleet" errors on standalone arrays
- purefb_userpolicy - Default context to the local array name to avoid errors from an empty context_names on newer Purity//FB releases
- purefb_userpolicy - Only send context_names when a context is set, and only default it for fleet members, fixing "not in a fleet" errors on standalone arrays
- purefb_userquota - Default context to the local array name to avoid errors from an empty context_names on newer Purity//FB releases
- purefb_userquota - Only send context_names when a context is set, and only default it for fleet members, fixing "not in a fleet" errors on standalone arrays
- purefb_virtualhost - Default context to the local array name to avoid errors from an empty context_names on newer Purity//FB releases
- purefb_virtualhost - Only send context_names when a context is set, and only default it for fleet members, fixing "not in a fleet" errors on standalone arrays

New Modules
-----------

- everpure.flashblade.purefb_s3_export_policy - Manage FlashBlade S3 Export Policies
- everpure.flashblade.purefb_s3acc_export - Manage FlashBlade Object Store Account exports

v1.25.1
=======

Bugfixes
--------

- purefb_info - Fixed bucket AttributeError

v1.25.0
=======

Minor Changes
-------------

- Add comprehensive testing infrastructure with pytest framework (#502)
- Add comprehensive unit tests for purefb.py utilities (get_system, purefb_argument_spec)
- Add coverage reporting with HTML and XML artifacts (#503)
- Add coverage summary to GitHub Actions job output (#503)
- Add pytest configuration and shared test fixtures (#502)
- Add test requirements and directory structure (#502)
- Add unit test execution to GitHub Actions CI workflow (#503)
- Add unit tests for common module utilities (#502)
- Add unit tests for purefb_eula module
- Add unit tests for purefb_info module
- Add unit tests for purefb_timeout module
- Add unit tests for simple modules (purefb_bladename, purefb_timeout, purefb_eula)
- Add unit tests for time_utils module with 100% coverage (#502)
- Expand test coverage from 15% to improve code quality and prevent regressions
- Removed multiple un-pythonic range iterations
- Standardize all import checks of Pure SDK to use the same variable name
- common - Add comprehensive docstrings to human_to_bytes, human_to_real, and get_local_tz functions (#494)
- common - Add get_error_message() utility function for safe API error extraction (#496)
- purefb - Add comprehensive docstrings to get_system and purefb_argument_spec functions (#494)
- purefb_fs - Added ``realm`` parameter to support creating filesystems in realms (requires Purity//FB 4.6.1+)
- purefb_info - Updated to use get_policies_all() method and added policy type breakdown to default output

Bugfixes
--------

- common - Add remove_duplicates() utility function for list deduplication
- common - Consolidate duplicate _findstr implementations to prevent UnboundLocalError
- common - Remove deprecated time conversion functions (replaced by time_utils)
- purefb - Fix unsafe res.errors[0].message access that could cause IndexError (#496)
- purefb_ad - Correct encryption type from ``arcfour-hma`` to ``arcfour-hmac``
- purefb_ad - Fix unsafe res.errors[0].message access that could cause IndexError (#497)
- purefb_admin - Fix unsafe res.errors[0].message access that could cause IndexError (#497)
- purefb_alert - Fix unsafe res.errors[0].message access that could cause IndexError (#497)
- purefb_apiclient - Fix unsafe res.errors[0].message access that could cause IndexError (#497)
- purefb_banner - Fix unsafe res.errors[0].message access that could cause IndexError (#497)
- purefb_bladename - Fix unsafe res.errors[0].message access that could cause IndexError (#497)
- purefb_bucket - Fix unsafe res.errors[0].message access that could cause IndexError (#497)
- purefb_bucket - Fixed issue creating bucket with no versioning incorrectly failing
- purefb_bucket - Fixed module.warn() calls to be compatible with Ansible 2.15+ by removing msg= parameter
- purefb_bucket_access - Fix unsafe res.errors[0].message access that could cause IndexError (#497)
- purefb_bucket_replica - Added safety checks for empty lists before accessing [0] index
- purefb_bucket_replica - Added validation for missing target parameter when creating new replica links
- purefb_bucket_replica - Check actual list length instead of unreliable total_item_count
- purefb_bucket_replica - Fix unsafe res.errors[0].message access that could cause IndexError (#497)
- purefb_bucket_replica - Fixed IndexError 'list index out of range' in get_connected() function
- purefb_bucket_replica - Fixed iteration anti-pattern using range(len()) that could cause IndexError
- purefb_certgrp - Fix unsafe res.errors[0].message access that could cause IndexError (#497)
- purefb_certs - Corrects typos in the parameter name.
- purefb_certs - Fix unsafe res.errors[0].message access that could cause IndexError (#498)
- purefb_certs - Fixes certificate_type name from array to appliance
- purefb_certs - Fixes issue where intermediate_certificate was not be applied to certificates.
- purefb_certs - Removes immutable field certificate_type for the patch operation.
- purefb_connect - Fix unsafe res.errors[0].message access that could cause IndexError (#498)
- purefb_connect - Use unified time conversion from time_utils module
- purefb_dns - Fix unsafe res.errors[0].message access that could cause IndexError (#498)
- purefb_dns - Use remove_duplicates() from common instead of local remove() function
- purefb_ds - Fix unsafe res.errors[0].message access that could cause IndexError (#498)
- purefb_dsrole - Fix unsafe res.errors[0].message access that could cause IndexError (#498)
- purefb_export - Fix unsafe res.errors[0].message access that could cause IndexError (#498)
- purefb_fleet - Fix unsafe res.errors[0].message access that could cause IndexError (#498)
- purefb_fs - Consolidated duplicate get_fs() function and fixed unsafe list access (#493)
- purefb_fs - Fix unsafe res.errors[0].message access that could cause IndexError (#498)
- purefb_fs - Fixed failure to apply policies to existing filesystems due to incorrect API check and non-existent patch method
- purefb_fs - Fixed issue where NFS export policies were applied even when both nfsv3 and nfsv4 were disabled
- purefb_fs - Fixed issue where SMB policies were applied even when smb parameter was set to false
- purefb_fs_replica - Fix unsafe res.errors[0].message access that could cause IndexError (#498)
- purefb_groupquota - Consolidated duplicate get_fs() function and fixed unsafe list access (#493)
- purefb_groupquota - Fix unsafe res.errors[0].message access that could cause IndexError (#498)
- purefb_hardware - Fix unsafe res.errors[0].message access that could cause IndexError (#499)
- purefb_info - Use unified time conversion from time_utils module
- purefb_keytabs - Fix unsafe res.errors[0].message access that could cause IndexError (#499)
- purefb_kmip - Fix unsafe res.errors[0].message access that could cause IndexError (#499)
- purefb_lag - Fix unsafe res.errors[0].message access that could cause IndexError (#499)
- purefb_lifecycle - Fix unsafe res.errors[0].message access that could cause IndexError (#499)
- purefb_lifecycle - Use unified time conversion from time_utils module with proper None handling
- purefb_messages - Fix unsafe res.errors[0].message access that could cause IndexError (#499)
- purefb_network - Fix unsafe res.errors[0].message access that could cause IndexError (#499)
- purefb_ntp - Fix unsafe res.errors[0].message access that could cause IndexError (#499)
- purefb_ntp - Use remove_duplicates() from common instead of local remove() function
- purefb_phonehome - Fix unsafe res.errors[0].message access that could cause IndexError (#499)
- purefb_pingtrace - Fix unsafe res.errors[0].message access that could cause IndexError (#499)
- purefb_policy - Fix UnboundLocalError when policy string is not found
- purefb_policy - Fix unsafe res.errors[0].message access that could cause IndexError (#499)
- purefb_policy - Fixed AttributeError with empty policy rules
- purefb_policy - Use unified time conversion from time_utils module
- purefb_proxy - Fix unsafe res.errors[0].message access that could cause IndexError (#500)
- purefb_ra - Fix unsafe res.errors[0].message access that could cause IndexError (#500)
- purefb_remote_cred - Fix unsafe res.errors[0].message access that could cause IndexError (#500)
- purefb_s3acc - Fix unsafe res.errors[0].message access that could cause IndexError (#500)
- purefb_s3user - Fix unsafe res.errors[0].message access that could cause IndexError (#500)
- purefb_saml - Fix unsafe res.errors[0].message access that could cause IndexError (#500)
- purefb_saml - Fixed typo in model name
- purefb_server - Fix unsafe res.errors[0].message access that could cause IndexError (#500)
- purefb_smtp - Fix unsafe res.errors[0].message access that could cause IndexError (#500)
- purefb_snap - Consolidated duplicate get_fs() function and fixed unsafe list access (#493)
- purefb_snap - Fix unsafe res.errors[0].message access that could cause IndexError (#500)
- purefb_snmp_agent - Fix unsafe res.errors[0].message access that could cause IndexError (#500)
- purefb_snmp_mgr - Fix unsafe res.errors[0].message access that could cause IndexError (#500)
- purefb_subnet - Fix unsafe res.errors[0].message access that could cause IndexError (#500)
- purefb_syslog - Fix unsafe res.errors[0].message access that could cause IndexError (#501)
- purefb_target - Fix unsafe res.errors[0].message access that could cause IndexError (#501)
- purefb_tz - Fix UnboundLocalError when timezone string is not found
- purefb_tz - Fix unsafe res.errors[0].message access that could cause IndexError (#501)
- purefb_user - Fix unsafe res.errors[0].message access that could cause IndexError (#501)
- purefb_user - Fixed NameError by replacing deprecated AdminRole with ReferenceWritable when changing user roles
- purefb_user - Use unified time conversion from time_utils module
- purefb_userpolicy - Fix unsafe res.errors[0].message access that could cause IndexError (#501)
- purefb_userquota - Consolidated duplicate get_fs() function and fixed unsafe list access (#493)
- purefb_userquota - Fix unsafe res.errors[0].message access that could cause IndexError (#501)
- time_utils - Add unified time conversion module with proper error handling and input validation

New Modules
-----------

- everpure.flashblade.purefb_export - Manage filesystem exports on Everpure FlashBlade`
- everpure.flashblade.purefb_realm - Manage realms on Everpure FlashBlades

v1.24.0
=======

Bugfixes
--------

- purefb_ad - Ensure encryption algorithms used match the GUI values
- purefb_certs - Fix the syntax to generate a CSR
- purefb_ds - Fixed issue when creating pre-enabled management directory service

v1.23.1
=======

Minor Changes
-------------

- purefb_info - Added MAC address information for LAGs

Bugfixes
--------

- purefb_bucket_replica - Fixed IndexError crash in check loop
- purefb_pingtrace - Fiexed issue with XFM module when state is ping

v1.23.0
=======

Minor Changes
-------------

- purefa_ad - Added support for local servers using the ``server`` parameter.
- purefb_ad - Added test and rotate states
- purefb_ad - Remove doc references to FQDNs as SPNs are the required method.
- purefb_ad - Updated encryption algorithms to use correct values
- purefb_ds - Allow directory services to be modified for internal NFS servers
- purefb_ds - Update test state to allow specific tests to be run
- purefb_info - Added MAC address information for LAGs

Bugfixes
--------

- purefb_alert - Fixed issue with syntax error in update function
- purefb_bucket_replica - Fixed issue with ItemIterator error

v1.22.0
=======

Minor Changes
-------------

- module_utils/purefb - Remove `get_blade()` function as not required for REST v2
- purefb_admin - Remove references to unsupported API versions
- purefb_alert - Add new ``state`` of ``test`` to check alert manager configuration
- purefb_alert - Upgraded to REST v2
- purefb_banner - Upgraded to REST v2
- purefb_bladename - Upgraded to REST v2
- purefb_bucket - Added Fusion support
- purefb_bucket - Updated to REST v2
- purefb_bucket_access - Fusion support added
- purefb_bucket_replica - Add Fusion support
- purefb_bucket_replica - Upgraded to REST v2
- purefb_certgrp - Upgraded to REST v2
- purefb_connect - Added Fusion support
- purefb_connect - Remove references to unsupported API versions
- purefb_connect - Upgraded to REST v2
- purefb_ds - Added new state of ``test`` to enable directory services to run diagnostics test
- purefb_ds - Updated to REST v2
- purefb_dsrole - Upgraded to REST v2
- purefb_eula - Converted to REST v2
- purefb_fs - Added support for Fusion
- purefb_fs - Upgraded to use REST 2
- purefb_fs_replica - Upgraded to REST v2
- purefb_groupquota - Fusion support added
- purefb_groupquota - Upgraded to REST v2
- purefb_info - Upgraded to REST v2
- purefb_inventory - Upgraded to REST v2
- purefb_lifecycle - Fusion support added
- purefb_lifecycle - Upgraded to REST v2
- purefb_network - Upgraded to REST v2
- purefb_ntp - Upgraded to REST v2
- purefb_phonehome - Add new ``state`` of ``test`` to check phonehome configuration
- purefb_phonehome - Upgrwded to REST v2
- purefb_pingtrace - Ehanced JSON response for ping
- purefb_policy - Add Fusion support
- purefb_policy - Remove references to unsupported API versions
- purefb_policy - Upgraded to REST v2
- purefb_ra - Add new ``state`` of ``test`` to check remote support configuration
- purefb_remote_cred - Fusion support added
- purefb_remote_cred - Upgraded to REST v2
- purefb_s3acc - Fusion support added
- purefb_s3acc - Remove references to unsupported API versions
- purefb_s3user - Fusion support added
- purefb_snamp_agent - Upgraded to REST v2
- purefb_snap - Fusion support added
- purefb_snap - Upgraded to REST v2
- purefb_snmp_mgr - Add new ``state`` of ``test`` to check SNMP manager configuration
- purefb_snmp_mgr - Upgraded to REST v2
- purefb_subnet - Upgraded to REST v2
- purefb_syslog - Converted to REST v2
- purefb_target - Upgraded to REST v2
- purefb_userpolicy - Fusion support added
- purefb_userquota - Added Fusion support
- purefb_userquota - Upgraded to REST v2
- purefb_virtualhost - Fusion support added

New Modules
-----------

- everpure.flashblade.purefb_kmip - Manage FlashBlade KMIP server objects

v1.21.2
=======

v1.21.1
=======

Minor Changes
-------------

- purefb_ad - Revert removal of ``service`` parameter (breaking change). Added more logic to use of ``service`` parameter and recommend use of ``service_principals`` with service incorporated.

v1.21.0
=======

Minor Changes
-------------

- purefb_ad - ``service`` parameter removed to comply with underlying API structure. ``service`` should be included in the ``service_principals`` strings as shown in the documentation.
- purefb_saml - Added ``entity_id`` parameter
- purefb_snap - Add support to delete/eradicate remote snapshots, including the latest replica
- purefb_user - All AD users to have SSH keys and/or API tokens assigned, even if they have never accessed the FlashArray before. AD users must have ``ad_user`` set as ``true``.

Bugfixes
--------

- purefb_ad - Fixed issue where updating an AD account required unnecessary parameters.
- purefb_bucket - Fix versioning control and access rules for public buckets
- purefb_bucket - Fixed issue where a bucket with no versioning defined was incorrectly created.
- purefb_bucket - Fixed issue with default retention parameter
- purefb_bucket_access - Fixed typo in CORS rule definition
- purefb_certs - Fixed issues with importing external certificates
- purefb_certs - Updated email regex pattern to fix ``re`` failures
- purefb_dns - Fixed multiple issues for data DNS configuration
- purefb_fs - Ensured that NFS rules are emprty if requested filesystem is SMB only
- purefb_info - Fixed error when ``default`` subset fails if SMD has been disabled on the FLashBlade
- purefb_policy - Fixed typo when calling object store policy rule deletion
- purefb_s3user - Fixed typo in imported keys code
- purefb_subnet - Ensured prefix is required for subnet creation or update

v1.20.0
=======

Minor Changes
-------------

- purefb_ad - Add support for Global Catalog Servers
- purefb_dns - Added support for multiple DNS configurations.
- purefb_ds - SMB directory services deprecated from Purity//FB 4.5.2
- purefb_info - Add support for Active Directory Global Catalog Servers
- purefb_info - Added snapshot creation date-time and time_remaining, if snapshot is not deleted, to the ``snapshots`` response.
- purefb_info - Added support for multiple DNS configurations.
- purefb_policy - Snapshot policies can now have specific filesystems and/or replica links added or deletred from the policy
- purefb_proxy - Added support to update existing proxy
- purefb_proxy - Updated to REST v2
- purefb_s3user - Changed ``key_state`` state to be ``keystate`` as ``key_state`` is reserved.
- purefb_s3user - Changed ``remove_key`` parameter to ``key_name`` and add new ``state`` of ``key_state`` to allow a specificed key to be enabled/disabled using the new parameter ``enable_key``.
- purefb_s3user - Updated failure messages for applying policies to an object user account.
- purefb_subnet - ``prefix`` removed as a required parameter for updating an existing subnet

Bugfixes
--------

- purefb_bucket - Resolved issue with removing bucket quota
- purefb_info - Fixed issue after SMD Directory Services no longer avaible from REST 2.16
- purefb_policy - Fixed creation of snapshot policies with assigned filesystems and/or replica links
- purefb_s3acc - Fixed issue with public access config settings not being correctly for an account

New Modules
-----------

- everpure.flashblade.purefb_bucket_access - Manage FlashBlade bucket access policies
- everpure.flashblade.purefb_fleet - Manage Fusion Fleet
- everpure.flashblade.purefb_server - Manage FlashBlade servers

v1.19.2
=======

Bugfixes
--------

- purefb_bucket - Fixed issue with idempotency reported when ``hard_limit`` not provided.
- purefb_info - Fixed ``AttributeError`` for ``snapshot`` subset when snapshot had been created manually, rather than using a snapshot policy
- purefb_info - Fixed issue with admin token creation time and bucket policies
- purefb_policy - Fixed syntax error is account name.
- purefb_smtp - Fix errors that occurred after adding support for smtp encrpytion and using the module on older FlashBlades.
- purefb_snap - Fixed issue where ``target`` incorrectly required for a regular snapshot

v1.19.1
=======

Minor Changes
-------------

- purefb_bucket - Allow bucket quotas to be modified.

v1.19.0
=======

Minor Changes
-------------

- multiple - YAML lint fixes based on updated ``ansible-lint`` version
- purefb_info - Add ``time_remaining_status`` to bucket information from REST 2.14
- purefb_info - Expose SMTP encryption mode
- purefb_policy - Add new policy type of ``worm`` which is availble from Purity//FB 4.5.0
- purefb_smtp - Add encryption mode support from Purity//FB 4.5.0
- purefb_snap - Change ``targets`` to ``target` and from ``list`` to ``str``. ``targets`` added as alias and code to ensure existing list in playbooks is translated as a string.
- purefb_syslog - Enable ``services`` parameter and also the ability update existing syslog servers from REST 2.14

Bugfixes
--------

- purefb_certs - Fix issue with importing certificates
- purefb_certs - Fix parameter mispelling of ``intermeadiate_cert`` to ``intermediate_cert``. Keep original mispelling as an alias.
- purefb_ds - Initialize variable correctly
- purefb_policy - Initialize variable correctly
- purefb_ra - Fix incorrect import statement
- purefb_snap - Fix issue with immeadiate remote snapshots not executing

New Modules
-----------

- everpure.flashblade.purefb_saml - Manage FlashBlade SAML2 service and identity providers

v1.18.0
=======

Minor Changes
-------------

- all - add ``disable_warnings`` parameters
- purefb_bucket - Add ``safemode`` option for ``retention_mode``
- purefb_certs - Update module to use REST v2 code. This brings in new parameters for certificate management.
- purefb_fs - Set default for group_ownership to be creator
- purefb_ra - Add ``duration`` option from REST 2.14
- purefb_ra - Update to REST2

Bugfixes
--------

- purefb_fs - Fix conflict with SMB mode and ACL safeguarding
- purefb_fs - Fix error checking for SMB parameter in non-SMB filesystem
- purefb_info - Fix space reporting issue

v1.17.0
=======

Minor Changes
-------------

- purefb_bucket - Add support for strict 17a-4 WORM compliance.
- purefb_connect - Increase Fan-In and Fan-Out maximums
- purefb_fs - Add ``group_ownership`` parameter from Purity//FB 4.4.0.
- purefb_info - Show array network access policy from Purity//FB 4.4.0
- purefb_policy - Add support for network access policies from Purity//FB 4.4.0

v1.16.0
=======

Minor Changes
-------------

- purefb_ds - Add `force_bind_password` parameter to allow module to be idempotent.

Bugfixes
--------

- purefb_bucket - Changed logic to allow complex buckets to be created in a single call, rather than having to split into two tasks.
- purefb_lag - Enable LAG port configuration with multi-chassis
- purefb_timeout - Fixed arithmetic error that resulted in module incorrectly reporting changed when no change was required.

v1.15.0
=======

Minor Changes
-------------

- purefb_bucket - Add support for public buckets
- purefb_bucket - From REST 2.12 the `mode` parameter default changes to `multi-site-writable`.
- purefb_fs - Added SMB Continuous Availability parameter. Requires REST 2.12 or higher.
- purefb_info - Added enhanced information for buckets, filesystems and snapshots, based on new features in REST 2.12
- purefb_s3acc - Add support for public buckets
- purefb_s3acc - Remove default requirements for ``hard_limit`` and ``default_hard_limit``

Bugfixes
--------

- purefb_info - Added missing object lock retention details if enabledd

New Modules
-----------

- everpure.flashblade.purefb_hardware - Manage FlashBlade Hardware

v1.14.0
=======

Minor Changes
-------------

- purefb_bucket_replica - Added support for cascading replica links
- purefb_info - New fields to display free space (remaining quota) for Accounts and Buckets. Space used by destroyed buckets is split out from virtual field to new destroyed_virtual field
- purefb_info - Report encryption state in SMB client policy rules
- purefb_info - Report more detailed space data from Purity//FB 4.3.0
- purefb_policy - Add deny effect for object store policy rules. Requires Purity//FB 4.3.0+
- purefb_policy - Added parameter to define object store policy description

Bugfixes
--------

- purefb_userpolicy - Fixed `show` state for all user policies

v1.13.1
=======

Minor Changes
-------------

- purefb_policy - Add new and updated policy access rights

Bugfixes
--------

- purefb_info - Fixed missing atributes for SMB client policy rules

v1.13.0
=======

v1.12.0
=======

Minor Changes
-------------

- purefb_fs - Added support for SMB client and share policies
- purefb_fs_replica - Added support to delete filesystem replica links from REST 2.10
- purefb_info - Add drive type in drives subset for //S and //E platforms. Only available from REST 2.9.
- purefb_info - Added support for SMB client and share policies
- purefb_policy - Added support for SMB client and share policies
- purefb_s3acc - Allow human readable quota sizes; eg. 1T, 230K, etc
- purefb_s3user - Add new boolean parameter I(multiple_keys) to limit access keys for a user to a single key.

Bugfixes
--------

- purefb_bucket - Fixed bucket type mode name typo
- purefb_fs - Fixed issue with incorrect promotion state setting

v1.11.0
=======

Minor Changes
-------------

- purefb_info - Added `encryption` and `support_keys` information.
- purefb_info - Added bucket quota and safemode information per bucket
- purefb_info - Added security update version for Purity//FB 4.0.2, or higher
- purefb_info - Updated object store account information
- purefb_inventory - Added `part_number` to hardware item information.
- purefb_policy - Added support for multiple rules in snapshot policies
- purefb_proxy - Added new boolean parameter `secure`. Default of true (for backwards compatability) sets the protocol to be `https://`. False sets `http://`
- purefb_s3acc - Added support for default bucket quotas and hard limits
- purefb_s3acc - Added support for object account quota and hard limit

Bugfixes
--------

- purefb_info - Fixed issue when more than 10 buckets have lifecycle rules.
- purefb_s3user - Fix incorrect response when bad key/secret pair provided for new user

New Modules
-----------

- everpure.flashblade.purefb_pingtrace - Employ the internal FlashBlade ping and trace mechanisms

v1.10.0
=======

Minor Changes
-------------

- All - Update documentation examples with FQCNs
- purefb_ad - Allow service to be a list
- purefb_bucket - Allow setting of bucket type to support VSO - requires Purity//FB 3.3.3 or higher
- purefb_certs - Fix several misspellings of certificate
- purefb_info - Added filesystem default, user and group quotas where available
- purefb_info - Expose object store bucket type from Purity//FB 3.3.3
- purefb_info - Show information for current timezone
- purefb_policy - Allow rename of NFS Export Policies from Purity//FB 3.3.3
- purefb_tz - Add support for FlashBlade timezone management

Bugfixes
--------

- purefb_connect - Resolve connection issues between two FBs that are throttling capable
- purefb_policy - Fix incorrect API call for NFS export policy rule creation

New Modules
-----------

- everpure.flashblade.purefb_messages - List FlashBlade Alert Messages
- everpure.flashblade.purefb_tz - Configure Pure Storage FlashBlade timezone

v1.9.0
======

Minor Changes
-------------

- purefb_admin - New module to manage global admin settings
- purefb_connect - Add support for array connections to have bandwidth throttling defined
- purefb_fs - Add support for NFS export policies
- purefb_info - Add NFS export policies and rules
- purefb_info - Show array connections bandwidth throttle information
- purefb_policy - Add NFS export policies, with rules, as a new policy type
- purefb_policy - Add support for Object Store Access Policies, associated rules and user grants
- purefb_policy - New parameter `policy_type` added. For backwards compatability, default to `snapshot` if not provided.

v1.8.1
======

Minor Changes
-------------

- purefb.py - Use latest `pypureclient` SDK with fix for "best fit". No longer requires double login to negotiate best API version.

v1.8.0
======

Minor Changes
-------------

- purefb.py - Add check to ensure FlashBlade uses the latest REST version possible for Purity version installed
- purefb_info - Add object lifecycles rules to bucket subset
- purefb_lifecycle - Add support for updated object lifecycle rules. See documentation for details of new parameters.
- purefb_lifecycle - Change `keep_for` parameter to be `keep_previous_for`. `keep_for` is deprecated and will be removed in a later version.
- purefb_user - Add support for managing user public key and user unlock

Known Issues
------------

- purefb_lag - The mac_address field in the response is not populated. This will be fixed in a future FlashBlade update.

v1.7.0
======

Minor Changes
-------------

- purefb_groupquota - New module for manage individual filesystem group quotas
- purefb_lag - Add support for LAG management
- purefb_snap - Add support for immeadiate snapshot to remote connected FlashBlade
- purefb_subnet - Add support for multiple LAGs.
- purefb_userquota - New module for manage individual filesystem user quotas

Bugfixes
--------

- purefb_fs - Fix bug where changing the state of both NFS v3 and v4.1 at the same time ignored one of these.
- purefb_s3acc - Ensure S3 Account Name is always lowercase
- purefb_s3user - Ensure S3 Account Name is always lowercase
- purefb_subnet - Allow subnet creation with no gateway

New Modules
-----------

- everpure.flashblade.purefb_groupquota - Manage filesystem group quotas
- everpure.flashblade.purefb_lag - Manage FlashBlade Link Aggregation Groups
- everpure.flashblade.purefb_userquota - Manage filesystem user quotas

v1.6.0
======

Minor Changes
-------------

- purefb_ad - New module to manage Active Directory Account
- purefb_eula - New module to sign EULA
- purefb_info - Add Active Directory, Kerberos and Object Store Account information
- purefb_info - Add extra info for Purity//FB 3.2+ systems
- purefb_keytabs - New module to manage Kerberos Keytabs
- purefb_s3user - Add access policy option to user creation
- purefb_timeout - Add module to set GUI idle timeout
- purefb_userpolicy - New module to manage object store user access policies
- purefb_virtualhost - New module to manage API Clients
- purefb_virtualhost - New module to manage Object Store Virtual Hosts

New Modules
-----------

- everpure.flashblade.purefb_ad - Manage FlashBlade Active Directory Account
- everpure.flashblade.purefb_apiclient - Manage FlashBlade API Clients
- everpure.flashblade.purefb_eula - Sign Pure Storage FlashBlade EULA
- everpure.flashblade.purefb_keytabs - Manage FlashBlade Kerberos Keytabs
- everpure.flashblade.purefb_timeout - Configure Pure Storage FlashBlade GUI idle timeout
- everpure.flashblade.purefb_userpolicy - Manage FlashBlade Object Store User Access Policies
- everpure.flashblade.purefb_virtualhost - Manage FlashBlade Object Store Virtual Hosts

v1.5.0
======

Minor Changes
-------------

- purefb_certs - Add update functionality for array cert
- purefb_fs - Add multiprotocol ACL support
- purefb_info - Add information regarding filesystem multiprotocol (where available)
- purefb_info - Add new parameter to provide details on admin users
- purefb_info - Add replication performace statistics
- purefb_s3user - Add ability to remove an S3 users existing access key

Bugfixes
--------

- purefb_* - Return a correct value for `changed` in all modules when in check mode
- purefb_dns - Deprecate search paramerter
- purefb_dsrole - Resolve idempotency issue
- purefb_lifecycle - Fix error when creating new bucket lifecycle rule.
- purefb_policy - Ensure undeclared variables are set correctly
- purefb_s3user - Fix maximum access_key count logic

v1.4.0
======

Minor Changes
-------------

- purefb_banner - Module to manage the GUI and SSH login message
- purefb_certgrp - Module to manage FlashBlade Certificate Groups
- purefb_certs - Module to create and delete SSL certificates
- purefb_connect - Support idempotency when exisitng connection is incoming
- purefb_fs - Add new options for filesystem control (https://github.com/Pure-Storage-Ansible/FlashBlade-Collection/pull/81)
- purefb_fs - Default filesystem size on creation changes from 32G to ``unlimited``
- purefb_fs - Fix error in deletion and eradication of filesystem
- purefb_fs_replica - Remove condition to attach/detach policies on unhealthy replica-link
- purefb_info - Add support to list filesystem policies
- purefb_lifecycle - Module to manage FlashBlade Bucket Lifecycle Rules
- purefb_s3user - Add support for imported user access keys
- purefb_syslog - Module to manage syslog server configuration

Bugfixes
--------

- purefb_connect - Ensure changing encryption status on array connection is performed correctly
- purefb_connect - Fix breaking change created in purity_fb SDK 1.9.2 for deletion of array connections
- purefb_connect - Hide target array API token
- purefb_ds - Ensure updating directory service configurations completes correctly
- purefb_info - Fix issue getting array info when encrypted connection exists
- purefb_policy - Resolve multiple issues related to incorrect use of timezones

New Modules
-----------

- everpure.flashblade.purefb_banner - Configure Pure Storage FlashBlade GUI and SSH MOTD message
- everpure.flashblade.purefb_certgrp - Manage FlashBlade Certifcate Groups
- everpure.flashblade.purefb_certs - Manage FlashBlade SSL Certifcates
- everpure.flashblade.purefb_lifecycle - Manage FlashBlade object lifecycles
- everpure.flashblade.purefb_syslog - Configure Pure Storage FlashBlade syslog settings

v1.3.0
======

Release Summary
---------------

| Release Date: 2020-08-08
| This changlelog describes all changes made to the modules and plugins included in this collection since Ansible 2.9.0

Major Changes
-------------

- purefb_alert - manage alert email settings on a FlashBlade
- purefb_bladename - manage FlashBlade name
- purefb_bucket_replica - manage bucket replica links on a FlashBlade
- purefb_connect - manage connections between FlashBlades
- purefb_dns - manage DNS settings on a FlashBlade
- purefb_fs_replica - manage filesystem replica links on a FlashBlade
- purefb_inventory - get information about the hardware inventory of a FlashBlade
- purefb_ntp - manage the NTP settings for a FlashBlade
- purefb_phonehome - manage the phone home settings for a FlashBlade
- purefb_policy - manage the filesystem snapshot policies for a FlashBlade
- purefb_proxy - manage the phone home HTTP proxy settings for a FlashBlade
- purefb_remote_cred - manage the Object Store Remote Credentials on a FlashBlade
- purefb_snmp_agent - modify the FlashBlade SNMP Agent
- purefb_snmp_mgr - manage SNMP Managers on a FlashBlade
- purefb_target - manage remote S3-capable targets for a FlashBlade
- purefb_user - manage local ``pureuser`` account password on a FlashBlade

Minor Changes
-------------

- purefb_bucket - Versioning support added
- purefb_info - new options added for information collection
- purefb_network - Add replication service type
- purefb_s3user - Limit ``access_key`` recreation to 3 times
- purefb_s3user - return dict changed from ``ansible_facts`` to ``s3user_info``

Bugfixes
--------

- purefb_bucket - Add warning message if ``state`` is ``absent`` without ``eradicate:``
- purefb_fs - Add graceful exist when ``state`` is ``absent`` and filesystem not eradicated
- purefb_fs - Add warning message if ``state`` is ``absent`` without ``eradicate``
