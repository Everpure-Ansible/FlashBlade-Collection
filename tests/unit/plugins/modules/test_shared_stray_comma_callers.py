# Copyright: (c) 2027, Everpure Ansible Team <pure-ansible-team@everpuredata.com>
# GNU General Public License v3.0+ (see COPYING.GPLv3 or https://www.gnu.org/licenses/gpl-3.0.txt)

"""A name with a stray comma in a task that removes, in every module.

The array drops an empty entry of a list of names, so ``name,`` is ``name``
to it. A task that removes takes such a value for that name: the shared name
helpers of module_utils put the name in the place of the value, and the
module reads, compares and removes under it. Here main() of each module that
removes by name runs with the shared helpers as they are, for a task with a
plain name and for the same task with a stray comma, against a stand-in
client that answers as the array does. The two runs must send the same
requests and end alike.
"""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import fnmatch
import importlib
import inspect
import re
import sys
from contextlib import ExitStack
from unittest.mock import MagicMock, Mock, patch

import pytest

from plugins.module_utils import common as shared_common
from plugins.module_utils import purefb as shared_purefb
from plugins.module_utils import time_utils as shared_time_utils
from plugins.module_utils.version import LooseVersion as RealLooseVersion

# Mock external dependencies before importing the modules
sys.modules["pypureclient"] = MagicMock()
sys.modules["pypureclient.flashblade"] = MagicMock()
sys.modules["urllib3"] = MagicMock()
sys.modules["distro"] = MagicMock()

# Mock ansible_collections module structure
sys.modules["ansible_collections"] = MagicMock()
sys.modules["ansible_collections.everpure"] = MagicMock()
sys.modules["ansible_collections.everpure.flashblade"] = MagicMock()
sys.modules["ansible_collections.everpure.flashblade.plugins"] = MagicMock()
sys.modules["ansible_collections.everpure.flashblade.plugins.module_utils"] = (
    MagicMock()
)
sys.modules["ansible_collections.everpure.flashblade.plugins.module_utils.purefb"] = (
    MagicMock()
)
sys.modules["ansible_collections.everpure.flashblade.plugins.module_utils.common"] = (
    MagicMock()
)
sys.modules["ansible_collections.everpure.flashblade.plugins.module_utils.version"] = (
    MagicMock()
)
# The time helpers themselves, as the test file of purefb_lifecycle binds
# them: a module that is imported here first is the one its own test file
# gets.
sys.modules[
    "ansible_collections.everpure.flashblade.plugins.module_utils.time_utils"
] = shared_time_utils

REST_VERSION = "2.30"
FILTER = re.compile(r"([\w.]+)\s*=\s*'((?:[^'\\]|\\.)*)'")
# A name with a comma before or after it, and the name it is
STRAY = ["{0},", ",{0}", "{0},,", " {0} , "]
# Values that stay the name of no object: two names, a pattern, commas only
NO_NAME = ["{0},object2", "{0}*", "*", ","]
WARNING = re.compile(
    r"is not the name of one |entries left out, none is the name of one object"
    r"|so nothing is removed\.$"
)


class ApiError:
    """One error of an answer, as the SDK models it."""

    def __init__(self, context, message):
        self.context = context
        self.message = message


class ErrorResponse:
    """An answer that is not 200, as the SDK models it: errors and no items."""

    def __init__(self, status_code, errors):
        self.status_code = status_code
        self.errors = errors
        self.headers = None


class ValidResponse:
    """An answer with status 200, as the SDK models it: items and no errors."""

    def __init__(self, items):
        self.status_code = 200
        self.items = items
        self.total_item_count = len(items)
        self.errors = []
        self.headers = None


class Item:
    """An object as the SDK models it: a field the array left out is None."""

    def __init__(self, **fields):
        self.__dict__.update(fields)

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return None


def ok(items=()):
    return ValidResponse(list(items))


def missing():
    return ErrorResponse(400, [ApiError(None, "Object does not exist.")])


def ref(name, **fields):
    return Item(name=name, id="id-" + name.lower(), resource_type="type", **fields)


def entries(names):
    """The names of a names parameter as the array reads it: a comma
    separates names and an empty entry is dropped."""
    found = []
    for name in names or []:
        found.extend(part.strip() for part in str(name).split(",") if part.strip())
    return found


def none(client, kwargs):
    """A read by scope that holds nothing: no member, no use, no server."""
    if client.scope_is_missing(kwargs):
        return missing()
    return ok([])


def one(**fields):
    """A read by scope that holds one object with these fields."""

    def answer(client, kwargs):
        if client.scope_is_missing(kwargs):
            return missing()
        item = client.item("member1", kwargs)
        for key, value in fields.items():
            setattr(item, key, value)
        return ok([item])

    return answer


def members(attribute, *names, **fields):
    """A read by scope that holds one member of each of these names."""

    def answer(client, kwargs):
        if client.scope_is_missing(kwargs):
            return missing()
        items = []
        for name in names:
            item = client.item(name, kwargs)
            setattr(item, attribute, ref(name, **fields))
            items.append(item)
        return ok(items)

    return answer


def named(*names):
    """A read by scope that holds one object of each of these names."""

    def answer(client, kwargs):
        if client.scope_is_missing(kwargs):
            return missing()
        return ok([client.item(name, kwargs) for name in names])

    return answer


def _held_entities(client, kwargs):
    if client.scope_is_missing(kwargs):
        return missing()
    if not kwargs.get("paths"):
        return ok([])
    return ok(
        [
            Item(
                id="id-entity1",
                name="entity1",
                file_system=ref(kwargs["file_system_names"][0]),
                path=kwargs["paths"][0],
                status="applied",
            )
        ]
    )


def _resource_access(client, kwargs):
    terms = dict(FILTER.findall(str(kwargs.get("filter") or "")))
    return ok(
        [
            Item(
                id="id-access1",
                name="access1",
                resource=Item(
                    name="object1", resource_type=terms.get("resource.resource_type")
                ),
                scope=Item(
                    name="realm1", resource_type=terms.get("scope.resource_type")
                ),
            )
        ]
    )


def _policy_users(client, kwargs):
    if client.task.get("user"):
        return members("member", "account1/user1")(client, kwargs)
    return none(client, kwargs)


def _share_rules(client, kwargs):
    if client.task.get("principal"):
        return one(principal="Everyone", name="rule1", change="allow")(client, kwargs)
    return None


def _topology_members(client, kwargs):
    if client.scope_is_missing(kwargs):
        return missing()
    return ok(
        [
            Item(name=name, member=Item(name=name, resource_type=kind))
            for name, kind in (
                ("array2", "remote-arrays"),
                ("array3", "remote-arrays"),
                ("group2", "topology-groups"),
                ("group3", "topology-groups"),
            )
        ]
    )


def _settings(client, kwargs):
    if kwargs.get("names") is None:
        return ok([client.item("settings1", kwargs, "syslog_servers_settings")])
    return None


# What the array holds for a module beyond an object of each plain name: the
# answer to a read ("read:<resource>") and fields of the objects of a
# resource.
ANSWERS = {
    "purefb_bucket_access": {
        "read:buckets_bucket_access_policies_rules": named("rule1", "rule2"),
        "read:buckets_cross_origin_resource_sharing_policies_rules": named(
            "rule1", "rule2"
        ),
    },
    "purefb_bucket_replica": {
        "read:bucket_replica_links": one(
            remote=ref("array2"),
            remote_bucket=ref("object1"),
            remote_credentials=ref("array2/cred1"),
            paused=False,
            cascading_enabled=False,
            direction="outbound",
        )
    },
    "purefb_certgrp": {
        "read:certificate_groups_certificates": members("member", "cert1", "cert2")
    },
    "purefb_ds": {
        "directory_services": {
            "uris": ["ldap://192.0.2.1"],
            "nfs": Item(nis_domains=["example.com"], nis_servers=["192.0.2.1"]),
        }
    },
    "purefb_fleet": {
        "read:fleets": lambda client, kwargs: ok([Item(name="object1", is_local=True)]),
        "read:fleets_members": members(
            "member", "array1", "array2", "array3", is_local=False
        ),
        "fleets_members": {"status": "joined"},
    },
    "purefb_fs_replica": {
        "read:file_system_replica_links": one(
            remote=ref("array2"),
            remote_file_system=ref("object1"),
            policies=[ref("policy1")],
            direction="outbound",
            link_type="full-replica",
        )
    },
    "purefb_groupquota": {
        "read:quotas_groups": one(
            group=Item(name="group1", id=5001), quota=1073741824, name="object1/5001"
        )
    },
    "purefb_legal_hold": {"read:legal_holds_held_entities": _held_entities},
    "purefb_local_ds": {"read:servers": none},
    "purefb_local_group": {"read:directory_services_local_groups_members": none},
    "purefb_mgmt_auth_policy": {
        "read:management_authentication_policies_members": none
    },
    "purefb_mgmt_policy": {"read:management_access_policies_members": none},
    "purefb_object_role": {
        "read:object_store_roles_object_store_access_policies": members(
            "policy", "account1/policy1", "account1/policy2"
        )
    },
    "purefb_policy": {
        "read:object_store_access_policies_object_store_users": _policy_users,
        "read:smb_share_policies_rules": _share_rules,
    },
    "purefb_public_key": {"read:public_keys_uses": none},
    "purefb_resource_access": {"read:resource_accesses": _resource_access},
    "purefb_s3acc": {"read:buckets": none},
    "purefb_s3user": {
        "object_store_access_keys": {"user": ref("account1/object1")},
    },
    "purefb_ssh_ca_policy": {"read:ssh_certificate_authority_policies_members": none},
    "purefb_syslog_settings": {
        "read:syslog_servers_settings": _settings,
        "syslog_servers_settings": {"ca_certificate": ref("ca1")},
    },
    "purefb_telemetry_policy": {
        "read:telemetry_metrics_collections": lambda client, kwargs: ok(
            [Item(name="collection1")]
        )
    },
    "purefb_tgroup": {
        "read:fleets": lambda client, kwargs: ok([Item(name="fleet1")]),
        "read:topology_groups_members": _topology_members,
    },
    "purefb_userpolicy": {
        "read:object_store_access_policies_object_store_users": members(
            "policy", "policy1", "policy2"
        )
    },
}


class Client:
    """Stands in for the SDK client of an array.

    Every plain name is the name of an object of every resource. A read by
    name takes a comma as a separator of names, drops an empty entry and
    reads ``*`` as a pattern, as the array does. A read by filter is
    answered with the one object the filter asks for, a read by a scope
    with one object of that scope. A request that removes or changes drops
    an empty entry as well and refuses a list of two names and a pattern.
    Every request is recorded.
    """

    def __init__(self, name, task):
        self.requests = []
        self.task = task
        self.answers = ANSWERS.get(name, {})

    def __getattr__(self, method):
        if method.startswith("_"):
            raise AttributeError(method)

        def request(*args, **kwargs):
            assert not args, (method, args)
            verb, unused, kind = method.partition("_")
            if method == "get_versions":
                minor = int(REST_VERSION.split(".")[1])
                return ok("2.{0}".format(n) for n in range(minor + 1))
            self.requests.append((method, kwargs))
            if method == "get_arrays":
                return ok([Item(name="array1", id="id-array1")])
            if verb == "get":
                return self.read(kind, kwargs)
            return self.write(kind, kwargs)

        return request

    def scopes(self, kwargs):
        return dict(
            (key, entries(value))
            for key, value in kwargs.items()
            if key.endswith("_names")
            and key not in ("context_names", "names")
            and value
        )

    def scope_is_missing(self, kwargs):
        return bool(
            [
                name
                for names in self.scopes(kwargs).values()
                for name in names
                if "*" in name
            ]
        )

    def item(self, name, kwargs, kind=None, filtered=()):
        fields = dict(
            name=name,
            id="id-" + name.lower(),
            destroyed=False,
            enabled=True,
            is_local=True,
            status="connected",
            account=ref("account1"),
            bucket=ref("bucket1"),
            member=ref("fs1"),
            policy=ref("policy1"),
            server=ref("server1"),
            remote=ref("array2"),
            source=ref("fs1"),
            realms=[],
            rules=[],
            members=[],
            provisioned=1073741824,
        )
        if "/" in name:
            owner, leaf = name.rsplit("/", 1)
            fields.update(account=ref(owner), bucket=ref(owner), rule_id=leaf)
        elif "." in name and "@" not in name:
            owner, leaf = name.split(".", 1)
            fields.update(source=ref(owner), suffix=leaf)
        for key, names in self.scopes(kwargs).items():
            fields[key[: -len("_names")]] = ref(names[0])
        made = {}
        for path, value in filtered:
            head, unused, leaf = path.partition(".")
            if not leaf:
                fields[head] = value
                continue
            if head not in made:
                made[head] = Item(id="id-" + value.lower(), resource_type="type")
                fields[head] = made[head]
            setattr(made[head], leaf.split(".")[-1], value)
        fields.update(self.answers.get(kind, {}))
        return Item(**fields)

    def read(self, kind, kwargs):
        answer = self.answers.get("read:" + kind)
        if answer is not None:
            answer = answer(self, kwargs)
            if answer is not None:
                return answer
        if kind == "fleets":
            # the array is in no fleet
            return ok([])
        filtered = FILTER.findall(str(kwargs.get("filter") or ""))
        if [value for unused, value in filtered if "*" in value]:
            return ok([])
        if kwargs.get("names") is not None:
            found = []
            for name in entries(kwargs["names"]):
                if "*" in name:
                    known = [
                        value for value in self.task.values() if isinstance(value, str)
                    ]
                    found.extend(
                        value
                        for value in known
                        if fnmatch.fnmatch(value.lower(), name.lower())
                    )
                else:
                    found.append(name)
            if self.scope_is_missing(kwargs):
                return missing()
            return ok([self.item(name, kwargs, kind, filtered) for name in found])
        if self.scope_is_missing(kwargs):
            return missing()
        if filtered:
            name = dict(filtered).get("name", "match1")
            return ok([self.item(name, kwargs, kind, filtered)])
        if self.scopes(kwargs):
            return ok([self.item("member1", kwargs, kind)])
        names = [value for value in self.task.values() if isinstance(value, str)]
        return ok([self.item(name, kwargs, kind) for name in names])

    def write(self, kind, kwargs):
        if self.scope_is_missing(kwargs):
            return missing()
        names = ["object1"]
        if kwargs.get("names") is not None:
            names = entries(kwargs["names"])
            if len(names) != 1 or "*" in names[0]:
                return ErrorResponse(
                    400,
                    [ApiError(None, "Cannot process more than one name at a time.")],
                )
        return ok([self.item(name, kwargs, kind) for name in names])


def sent(client):
    """The requests of a run: what is not a name or a flag is not compared."""

    def plain(value):
        if isinstance(value, (list, tuple)):
            return [plain(entry) for entry in value]
        if value is None or isinstance(value, (str, int, float, bool)):
            return value
        return "<model>"

    return [
        (method, dict((key, plain(value)) for key, value in sorted(kwargs.items())))
        for method, kwargs in client.requests
    ]


def writes(client):
    return [
        (method, kwargs)
        for method, kwargs in sent(client)
        if not method.startswith("get_")
    ]


def task(label, params, names=(), lists=()):
    return dict(label=label, params=params, names=list(names), lists=list(lists))


A = "absent"
# The removing tasks of each module: the options that name what is removed
# ("names"), and the list options whose entries do ("lists").
TASKS = {
    "purefb_ad": [
        task("absent", dict(name="object1", state=A), ["name"]),
        task(
            "absent in a server",
            dict(name="object1", server="server1", state=A),
            ["name", "server"],
        ),
    ],
    "purefb_alert": [
        task("absent", dict(address="object1@example.com", state=A), ["address"])
    ],
    "purefb_apiclient": [task("absent", dict(name="object1", state=A), ["name"])],
    "purefb_bucket": [
        task(
            "absent",
            dict(name="object1", account="account1", state=A),
            ["name", "account"],
        ),
        task(
            "eradicate",
            dict(name="object1", account="account1", state=A, eradicate=True),
            ["name", "account"],
        ),
    ],
    "purefb_bucket_access": [
        task("policy", dict(name="object1", state=A), ["name"]),
        task("rule", dict(name="object1", rule="rule1", state=A), ["name", "rule"]),
        task(
            "cors policy", dict(name="object1", policy_type="cors", state=A), ["name"]
        ),
        task(
            "cors rule",
            dict(name="object1", rule="rule1", policy_type="cors", state=A),
            ["name", "rule"],
        ),
    ],
    "purefb_bucket_lifecycle": [
        task(
            "absent",
            dict(bucket="bucket1", name="object1", state=A),
            ["bucket", "name"],
        )
    ],
    "purefb_bucket_replica": [
        task("absent", dict(name="object1", state=A), ["name"]),
        task(
            "absent with a target",
            dict(name="object1", target="array2", state=A),
            ["name", "target"],
        ),
    ],
    "purefb_certgrp": [
        task("absent", dict(name="object1", state=A), ["name"]),
        task(
            "members",
            dict(name="object1", certificates=["cert1", "cert2"], state=A),
            ["name"],
            ["certificates"],
        ),
    ],
    "purefb_certs": [task("absent", dict(name="object1", state=A), ["name"])],
    "purefb_dns": [task("absent", dict(name="object1", state=A), ["name"])],
    "purefb_ds": [
        task(
            "absent", dict(dstype="nfs", nfs_server="object1", state=A), ["nfs_server"]
        )
    ],
    "purefb_dsrole": [task("absent", dict(name="object1", state=A), ["name"])],
    "purefb_eviction_policy": [task("absent", dict(name="object1", state=A), ["name"])],
    "purefb_export": [
        task(
            "absent",
            dict(name="object1", filesystem="fs1", state=A),
            ["name", "filesystem"],
        ),
        task(
            "absent on a server",
            dict(name="object1", filesystem="fs1", server="server1", state=A),
            ["name", "filesystem", "server"],
        ),
    ],
    "purefb_fleet": [
        task("absent", dict(name="object1", state=A), ["name"]),
        task(
            "members",
            dict(name="object1", member_name=["array2", "array3"], state=A),
            ["name"],
            ["member_name"],
        ),
    ],
    "purefb_fs": [
        task("absent", dict(name="object1", state=A), ["name"]),
        task("eradicate", dict(name="object1", state=A, eradicate=True), ["name"]),
        task(
            "absent in a realm",
            dict(name="object1", realm="realm1", state=A),
            ["name", "realm"],
        ),
    ],
    "purefb_fs_junction": [task("absent", dict(name="object1", state=A), ["name"])],
    "purefb_fs_lock": [
        task(
            "locks of a path",
            dict(file_system="object1", target="locks", path=["/a"], state=A),
            ["file_system"],
        ),
        task(
            "open files",
            dict(file_system="object1", target="open_files", state=A),
            ["file_system"],
        ),
    ],
    "purefb_fs_replica": [
        task("absent", dict(name="object1", state=A), ["name"]),
        task(
            "absent with a target",
            dict(name="object1", target_array="array2", state=A),
            ["name", "target_array"],
        ),
        task(
            "policy",
            dict(name="object1", policy="policy1", state=A),
            ["name", "policy"],
        ),
    ],
    "purefb_groupquota": [
        task("by gid", dict(name="object1", gid=5001, state=A), ["name"]),
        task(
            "by name",
            dict(name="object1", gname="group1", state=A),
            ["name", "gname"],
        ),
    ],
    "purefb_keytabs": [task("absent", dict(name="object1", state=A), ["name"])],
    "purefb_kmip": [task("absent", dict(name="object1", state=A), ["name"])],
    "purefb_lag": [task("absent", dict(name="object1", state=A), ["name"])],
    "purefb_legal_hold": [
        task("absent", dict(name="object1", state=A), ["name"]),
        task(
            "path",
            dict(name="object1", file_system="fs1", path="/a", state=A),
            ["name", "file_system"],
        ),
        task(
            "release",
            dict(name="object1", file_system="fs1", path="/a", release=True),
            ["name", "file_system"],
        ),
    ],
    "purefb_lifecycle": [
        task(
            "absent",
            dict(bucket="bucket1", name="object1", state=A),
            ["bucket", "name"],
        )
    ],
    "purefb_local_ds": [task("absent", dict(name="object1", state=A), ["name"])],
    "purefb_local_group": [
        task(
            "absent",
            dict(name="object1", local_directory_service="lds1", state=A),
            ["name", "local_directory_service"],
        )
    ],
    "purefb_local_user": [
        task(
            "absent",
            dict(name="object1", local_directory_service="lds1", state=A),
            ["name", "local_directory_service"],
        )
    ],
    "purefb_mgmt_auth_policy": [
        task("absent", dict(name="object1", state=A), ["name"])
    ],
    "purefb_mgmt_policy": [task("absent", dict(name="object1", state=A), ["name"])],
    "purefb_mgmt_role": [
        task("role", dict(object="role", name="object1", state=A), ["name"]),
        task(
            "policies of an admin",
            dict(
                object="admin_attach",
                admin="object1",
                policies=["policy1", "policy2"],
                state=A,
            ),
            ["admin"],
            ["policies"],
        ),
        task(
            "policies of a role mapping",
            dict(
                object="ds_attach",
                ds_role="object1",
                policies=["policy1", "policy2"],
                state=A,
            ),
            ["ds_role"],
            ["policies"],
        ),
    ],
    "purefb_network": [task("absent", dict(name="object1", state=A), ["name"])],
    "purefb_object_role": [
        task(
            "absent",
            dict(account="account1", name="object1", state=A),
            ["account", "name"],
        ),
        task(
            "policies to detach",
            dict(
                account="account1",
                name="object1",
                remove_access_policies=["policy1", "policy2"],
            ),
            [],
            ["remove_access_policies"],
        ),
    ],
    "purefb_oidc": [task("absent", dict(name="object1", state=A), ["name"])],
    "purefb_policy": [
        task(
            "snapshot", dict(name="object1", policy_type="snapshot", state=A), ["name"]
        ),
        task("nfs", dict(name="object1", policy_type="nfs", state=A), ["name"]),
        task(
            "smb client",
            dict(name="object1", policy_type="smb_client", state=A),
            ["name"],
        ),
        task(
            "smb share",
            dict(name="object1", policy_type="smb_share", state=A),
            ["name"],
        ),
        task("worm", dict(name="object1", policy_type="worm", state=A), ["name"]),
        task(
            "access",
            dict(name="object1", account="account1", policy_type="access", state=A),
            ["name", "account"],
        ),
        task(
            "rule of an access policy",
            dict(
                name="object1",
                account="account1",
                rule="rule1",
                policy_type="access",
                state=A,
            ),
            ["name", "account", "rule"],
        ),
        task(
            "user of an access policy",
            dict(
                name="object1",
                account="account1",
                user="user1",
                policy_type="access",
                state=A,
            ),
            ["name", "account", "user"],
        ),
        task(
            "file systems of a snapshot policy",
            dict(
                name="object1",
                policy_type="snapshot",
                filesystem=["fs1", "fs2"],
                state=A,
            ),
            ["name"],
            ["filesystem"],
        ),
        task(
            "replica links of a snapshot policy",
            dict(
                name="object1",
                policy_type="snapshot",
                replica_link=["fs1", "fs2"],
                state=A,
            ),
            ["name"],
            ["replica_link"],
        ),
        task(
            "rule of an nfs policy",
            dict(name="object1", policy_type="nfs", client="10.0.0.0/8", state=A),
            ["name"],
        ),
        task(
            "rule of a network access policy",
            dict(name="object1", policy_type="network", client="10.0.0.0/8", state=A),
            ["name"],
        ),
        task(
            "rule of an smb share policy",
            dict(
                name="object1", policy_type="smb_share", principal="Everyone", state=A
            ),
            ["name"],
        ),
    ],
    "purefb_public_key": [task("absent", dict(name="object1", state=A), ["name"])],
    "purefb_quota_policy": [task("absent", dict(name="object1", state=A), ["name"])],
    "purefb_realm": [
        task("absent", dict(name="object1", state=A), ["name"]),
        task("eradicate", dict(name="object1", state=A, eradicate=True), ["name"]),
    ],
    "purefb_realm_connection": [
        task(
            "absent",
            dict(realm="object1", remote_realm="realm2", state=A),
            ["realm", "remote_realm"],
        ),
        task("keys", dict(realm="object1", invalidate_keys=True), ["realm"]),
    ],
    "purefb_remote_cred": [
        task(
            "absent",
            dict(name="object1", target="array2", state=A),
            ["name", "target"],
        )
    ],
    "purefb_resource_access": [
        task(
            "absent",
            dict(
                resource_type="file-systems",
                resource_name="object1",
                scope_type="realms",
                scope_name="realm1",
                state=A,
            ),
            ["resource_name", "scope_name"],
        )
    ],
    "purefb_s3_export_policy": [
        task("absent", dict(name="object1", state=A), ["name"])
    ],
    "purefb_s3acc": [task("absent", dict(name="object1", state=A), ["name"])],
    "purefb_s3acc_export": [
        task(
            "absent",
            dict(account="object1", server="server1", state=A),
            ["account", "server"],
        )
    ],
    "purefb_s3user": [
        task(
            "absent",
            dict(name="object1", account="account1", state=A),
            ["name", "account"],
        ),
        task(
            "access key",
            dict(
                name="object1",
                account="account1",
                state="remove_key",
                key_name="PSFBIKZFAAAA",
            ),
            ["name", "account", "key_name"],
        ),
    ],
    "purefb_saml": [task("absent", dict(name="object1", state=A), ["name"])],
    "purefb_server": [task("absent", dict(name="object1", state=A), ["name"])],
    "purefb_snap": [
        task("absent", dict(name="fs1", suffix="object1", state=A), ["name", "suffix"]),
        task(
            "eradicate",
            dict(name="fs1", suffix="object1", state=A, eradicate=True),
            ["name", "suffix"],
        ),
        task(
            "policies to detach",
            dict(name="fs1", suffix="object1", detach_policies=["policy1", "policy2"]),
            ["name", "suffix"],
            ["detach_policies"],
        ),
        task(
            "every policy",
            dict(name="fs1", suffix="object1", detach_all_policies=True),
            ["name", "suffix"],
        ),
    ],
    "purefb_snmp_mgr": [task("absent", dict(name="object1", state=A), ["name"])],
    "purefb_ssh_ca_policy": [task("absent", dict(name="object1", state=A), ["name"])],
    "purefb_subnet": [task("absent", dict(name="object1", state=A), ["name"])],
    "purefb_syslog": [task("absent", dict(name="object1", state=A), ["name"])],
    "purefb_syslog_settings": [
        task("absent", dict(name="object1", state=A), ["name"]),
        task("clear", dict(name="object1", ca_certificate=""), ["name"]),
    ],
    "purefb_target": [task("absent", dict(name="object1", state=A), ["name"])],
    "purefb_telemetry_policy": [
        task("absent", dict(name="object1", state=A), ["name"])
    ],
    "purefb_telemetry_target": [
        task("absent", dict(name="object1", state=A), ["name"])
    ],
    "purefb_tgroup": [
        task("absent", dict(name="object1", state=A), ["name"]),
        task(
            "arrays",
            dict(name="object1", array=["array2", "array3"], state=A),
            ["name"],
            ["array"],
        ),
        task(
            "groups",
            dict(name="object1", tgroup=["group2", "group3"], state=A),
            ["name"],
            ["tgroup"],
        ),
    ],
    "purefb_tls_policy": [task("absent", dict(name="object1", state=A), ["name"])],
    "purefb_user": [task("absent", dict(name="object1", state=A), ["name"])],
    "purefb_userpolicy": [
        task(
            "absent",
            dict(
                name="object1",
                account="account1",
                policy=["policy1", "policy2"],
                state=A,
            ),
            ["name", "account"],
            ["policy"],
        )
    ],
    "purefb_userquota": [
        task("by uid", dict(name="object1", uid=5001, state=A), ["name"]),
        task(
            "by name",
            dict(name="object1", uname="user1", state=A),
            ["name", "uname"],
        ),
    ],
    "purefb_virtualhost": [task("absent", dict(name="object1", state=A), ["name"])],
}
MODULES = dict(
    (name, importlib.import_module("plugins.modules." + name)) for name in TASKS
)
# module, task and option of every value that names what a task removes
CASES = [
    (name, index, option)
    for name in sorted(TASKS)
    for index, removal in enumerate(TASKS[name])
    for option in removal["names"] + removal["lists"]
]
IDS = [
    "{0}: {1}: {2}".format(name, TASKS[name][index]["label"], option)
    for name, index, option in CASES
]
EVERY_NAME = pytest.mark.parametrize("name,index,option", CASES, ids=IDS)
# Names in which a * is no pattern: the array stores it in the name of a
# lifecycle rule, and the name of a DNS configuration is compared with the
# names the array lists
NO_PATTERN = [
    ("purefb_bucket_lifecycle", "name"),
    ("purefb_lifecycle", "name"),
    ("purefb_dns", "name"),
]
# the string options among them: each names one object
OPTIONS = [
    (case, ident)
    for case, ident in zip(CASES, IDS)
    if case[2] in TASKS[case[0]][case[1]]["names"]
]
EVERY_OPTION = pytest.mark.parametrize(
    "name,index,option",
    [case for case, ident in OPTIONS],
    ids=[ident for case, ident in OPTIONS],
)
EVERY_TASK = pytest.mark.parametrize(
    "name,index",
    [(name, index) for name in sorted(TASKS) for index in range(len(TASKS[name]))],
    ids=[
        "{0}: {1}".format(name, removal["label"])
        for name in sorted(TASKS)
        for removal in TASKS[name]
    ],
)
CHECK_MODE = pytest.mark.parametrize("check_mode", [False, True])
EVERY_STRAY = pytest.mark.parametrize("form", STRAY)


def given(name, index, option=None, form=None):
    """The options of a task, with one value in another form."""
    removal = TASKS[name][index]
    params = dict(removal["params"])
    if option in removal["lists"]:
        params[option] = [form.format(params[option][0])] + params[option][1:]
    elif option is not None:
        params[option] = form.format(params[option])
    return params


def run(name, index, option=None, form=None, check_mode=False, params=None):
    """Run main() of a module for a task; returns its module and client.

    The stand-in array holds what the task names with plain names, whatever
    form the values of the task have.
    """
    module_under_test = MODULES[name]
    if params is None:
        params = given(name, index, option, form)
    client = Client(name, TASKS[name][index]["params"])
    made = []

    def ansible_module(argument_spec, **kwargs):
        module = Mock()
        module.params = {}
        for key, spec in argument_spec.items():
            default = spec.get("default")
            if spec.get("type") == "bool" and isinstance(default, str):
                default = default.lower() == "true"
            module.params[key] = default
        assert set(params) <= set(module.params), set(params) - set(module.params)
        module.params.update(params, fb_url="array1.example.com", api_token="T-token")
        module.check_mode = check_mode
        module.fail_json.side_effect = SystemExit("fail_json called")
        module.exit_json.side_effect = SystemExit("exit_json called")
        made.append(module)
        return module

    with ExitStack() as stack:
        # every helper of module_utils the module imports, as it is
        for shared in (shared_common, shared_time_utils):
            for helper, real in vars(shared).items():
                if not (inspect.isfunction(real) or inspect.isclass(real)):
                    continue
                if getattr(real, "__module__", None) != shared.__name__:
                    continue
                if helper in vars(module_under_test):
                    stack.enter_context(patch.object(module_under_test, helper, real))
        for helper, real in (
            ("AnsibleModule", Mock(side_effect=ansible_module)),
            ("purefb_argument_spec", shared_purefb.purefb_argument_spec),
            ("get_system", Mock(return_value=client)),
            ("get_rest_api_version", Mock(return_value=REST_VERSION)),
            ("LooseVersion", RealLooseVersion),
        ):
            if helper in vars(module_under_test):
                stack.enter_context(patch.object(module_under_test, helper, real))
        for flag in [
            flag for flag in vars(module_under_test) if flag.startswith("HAS_")
        ]:
            stack.enter_context(patch.object(module_under_test, flag, True))
        stack.enter_context(
            patch.object(shared_common, "LooseVersion", RealLooseVersion)
        )
        try:
            module_under_test.main()
        except SystemExit:
            pass
    return made[0], client


def ended(module):
    """How a task ended: its result, and the warnings it gave."""
    return (
        module.exit_json.call_args_list,
        module.fail_json.call_args_list,
        module.warn.call_args_list,
    )


class TestStandInArray:
    """The plain task of each module is carried out against the stand-in:
    what the other tests compare with is a removal."""

    @EVERY_TASK
    def test_plain_name_is_removed(self, name, index):
        module, client = run(name, index)
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True
        assert writes(client)

    @EVERY_TASK
    def test_plain_name_in_check_mode_writes_nothing(self, name, index):
        module, client = run(name, index, check_mode=True)
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True
        assert writes(client) == []


class TestStrayCommaUnderARemovingTask:
    """``name,`` is ``name``: the task removes the object of that name."""

    @EVERY_STRAY
    @EVERY_NAME
    def test_task_is_the_task_of_the_plain_name(self, name, index, option, form):
        """The same requests, the same result, and no warning."""
        plain_module, plain_client = run(name, index)
        module, client = run(name, index, option, form)
        assert sent(client) == sent(plain_client)
        assert ended(module) == ended(plain_module)
        module.warn.assert_not_called()
        module.fail_json.assert_not_called()

    @EVERY_STRAY
    @EVERY_NAME
    def test_object_is_removed_under_its_name(self, name, index, option, form):
        """Changed, and no request carries the comma."""
        module, client = run(name, index, option, form)
        assert module.exit_json.call_args[1]["changed"] is True
        assert writes(client)
        for method, kwargs in sent(client):
            for key, value in kwargs.items():
                for entry in value if isinstance(value, list) else [value]:
                    if isinstance(entry, str) and key != "filter":
                        assert "," not in entry, (method, key, value)
                        assert entry == entry.strip(), (method, key, value)
        if option in TASKS[name][index]["lists"]:
            # the entry with the comma is removed, not only the others
            entry = TASKS[name][index]["params"][option][0]
            assert [
                value
                for method, kwargs in writes(client)
                for values in kwargs.values()
                for value in (values if isinstance(values, list) else [values])
                if isinstance(value, str) and entry in value
            ]

    @EVERY_STRAY
    @EVERY_NAME
    def test_check_mode_reports_the_removal_and_writes_nothing(
        self, name, index, option, form
    ):
        plain_module, plain_client = run(name, index, check_mode=True)
        module, client = run(name, index, option, form, check_mode=True)
        assert sent(client) == sent(plain_client)
        assert ended(module) == ended(plain_module)
        assert module.exit_json.call_args[1]["changed"] is True
        assert writes(client) == []
        module.warn.assert_not_called()

    @CHECK_MODE
    @EVERY_TASK
    def test_every_option_of_the_task_at_once(self, name, index, check_mode):
        """A stray comma in each value that names what is removed."""
        removal = TASKS[name][index]
        params = dict(removal["params"])
        for key in removal["names"]:
            params[key] = params[key] + ","
        for key in removal["lists"]:
            params[key] = [entry + "," for entry in params[key]]
        plain_module, plain_client = run(name, index, check_mode=check_mode)
        module, client = run(name, index, check_mode=check_mode, params=params)
        assert sent(client) == sent(plain_client)
        assert ended(module) == ended(plain_module)
        module.warn.assert_not_called()


class TestListOrPatternUnderARemovingTask:
    """Two names, a pattern and commas only stay the name of no object."""

    @pytest.mark.parametrize("form", NO_NAME)
    @CHECK_MODE
    @EVERY_OPTION
    def test_nothing_is_removed(self, name, index, option, check_mode, form):
        """No request that writes, no change, and one warning that says so."""
        if (name, option) in NO_PATTERN and "*" in form and "," not in form:
            pytest.skip("a * is no pattern in this name")
        module, client = run(name, index, option, form, check_mode=check_mode)
        module.fail_json.assert_not_called()
        assert writes(client) == []
        assert module.exit_json.call_args[1]["changed"] is False
        warnings = [call[0][0] for call in module.warn.call_args_list]
        assert len(warnings) == 1
        assert WARNING.search(warnings[0]), warnings[0]


# A name in several parts: module, task, option, the name, the name with a
# stray comma, and the name with a comma inside, which the array reads as two
# names
SEVERAL_PARTS = [
    ("purefb_fs", 0, "name", "realm1::object1", "realm1::object1,", "realm1,::object1"),
    (
        "purefb_fs_junction",
        0,
        "name",
        "realm1::object1",
        ",realm1::object1",
        "realm1,::object1",
    ),
    ("purefb_snap", 0, "name", "realm1::fs1", "realm1::fs1,,", "realm1,::fs1"),
    (
        "purefb_s3user",
        0,
        "account",
        "realm1::account1",
        "realm1::account1,",
        "realm1,::account1",
    ),
    (
        "purefb_bucket_lifecycle",
        0,
        "bucket",
        "realm1::bucket1",
        " realm1::bucket1 , ",
        "realm1,::bucket1",
    ),
]
EVERY_NAME_IN_PARTS = pytest.mark.parametrize(
    "name,index,option,plain,stray,inside",
    SEVERAL_PARTS,
    ids=["{0}: {1}".format(case[0], case[2]) for case in SEVERAL_PARTS],
)


class TestStrayCommaAndANameInSeveralParts:
    """The stray comma is dropped from the whole value, before a module
    splits the name into its parts."""

    @CHECK_MODE
    @EVERY_NAME_IN_PARTS
    def test_stray_comma_around_the_whole_name_is_dropped(
        self, name, index, option, plain, stray, inside, check_mode
    ):
        """realm1::name, is realm1::name: the same requests, the same end."""
        params = dict(TASKS[name][index]["params"])
        params[option] = plain
        plain_module, plain_client = run(
            name, index, check_mode=check_mode, params=params
        )
        params = dict(params)
        params[option] = stray
        module, client = run(name, index, check_mode=check_mode, params=params)
        assert sent(client) == sent(plain_client)
        assert ended(module) == ended(plain_module)
        assert module.exit_json.call_args[1]["changed"] is True
        assert bool(writes(client)) is not check_mode
        module.warn.assert_not_called()
        module.fail_json.assert_not_called()

    @CHECK_MODE
    @EVERY_NAME_IN_PARTS
    def test_comma_inside_the_name_is_the_name_of_no_object(
        self, name, index, option, plain, stray, inside, check_mode
    ):
        """realm1,::name is two names to the array: nothing is removed."""
        params = dict(TASKS[name][index]["params"])
        params[option] = inside
        module, client = run(name, index, check_mode=check_mode, params=params)
        module.fail_json.assert_not_called()
        assert writes(client) == []
        assert module.exit_json.call_args[1]["changed"] is False
        assert len(module.warn.call_args_list) == 1
