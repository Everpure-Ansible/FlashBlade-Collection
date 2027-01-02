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
module: purefb_connect
version_added: '1.0.0'
short_description: Manage replication connections between two FlashBlades
description:
- Manage replication connections to specified remote FlashBlade system
- The connection a fleet holds to one of its members (type
  C(fleet-management)) is not a replication connection and is not taken for
  the connection to the array at I(target_url).
author:
- Everpure Ansible Team (@sdodsley) <pure-ansible-team@everpuredata.com>
options:
  state:
    description:
    - Create or delete replication connection
    - With C(absent) the bandwidth limits and the window times are not used
      and not checked. A I(target_url) that is empty is the address of no
      array, so there is no connection to remove and the task reports no
      change with a warning.
    default: present
    type: str
    choices: [ absent, present ]
  encrypted:
    description:
    - Define if replication connection is encrypted
    type: bool
    default: false
  target_url:
    description:
    - Management IP address of target FlashBlade system
    type: str
    required: true
  target_api:
    description:
    - API token for target FlashBlade system
    - Creating a connection creates a connection key on the target FlashBlade
      with this token. No connection key is created in check mode.
    - Required with C(state=present). With C(state=absent) it is needed only
      when the array holds a connection that another array formed, because
      such a connection is identified by the name of the array at I(target_url).
    type: str
  target_repl:
    description:
    - Replication IP address of target FlashBlade system
    - If not set at time of connection creation, will default to
      all the replication addresses available on the target array
      at the time of connection creation.
    type: list
    elements: str
    version_added: "1.9.0"
  default_limit:
    description:
    - Default maximum bandwidth threshold for outbound traffic in bytes.
    - B, K, M, or G units. See examples.
    - Must be 0 or between 5MB and 28GB
    - A 0 means no default limit. It removes the default limit of an
      existing connection, also a limit that the array stores as 0, and a
      new connection gets none. A 0 is never sent to the array as a limit.
    - The array refuses a change of the limits of a connection while bucket
      replica links exist.
    - Once exceeded, bandwidth throttling occurs
    type: str
    version_added: "1.9.0"
  window_limit:
    description:
    - Maximum bandwidth threshold for outbound traffic during the specified
      time range in bytes.
    - B, K, M, or G units. See examples.
    - Must be 0 or between 5MB and 28GB
    - A 0 means no window limit. It removes the window limit of an existing
      connection together with its window, also a limit that the array
      stores as 0, and a new connection gets none. I(window_start) and
      I(window_end) are not used then. A 0 is never sent to the array as a
      limit.
    - The array refuses a change of the limits of a connection while bucket
      replica links exist.
    - Once exceeded, bandwidth throttling occurs
    type: str
    version_added: "1.9.0"
  window_start:
    description:
    - The window start time.
    - The time must be set to the hour.
    type: str
    version_added: "1.9.0"
  window_end:
    description:
    - The window end time.
    - The time must be set to the hour.
    type: str
    version_added: "1.9.0"
  context:
    description:
    - Name of fleet member on which to perform the operation.
    - This requires the array receiving the request is a member of a fleet
      and the context name to be a member of the same fleet.
    - An array on a Purity//FB version without fleets (REST API below 2.17)
      takes no context. There the option is ignored and the task is carried
      out on the array that receives the request.
    type: str
    default: ""
    version_added: "1.22.0"
extends_documentation_fragment:
- everpure.flashblade.everpure.fb
"""

EXAMPLES = r"""
- name: Create a connection to remote FlashBlade system
  everpure.flashblade.purefb_connect:
    target_url: 10.10.10.20
    target_api: T-b3275b1c-8958-4190-9052-eb46b0bd09f8
    fb_url: 10.10.10.2
    api_token: T-91528421-fe42-47ee-bcb1-47eefb0a9220
- name: Create a connection to remote FlashBlade system with bandwidth limits
  everpure.flashblade.purefb_connect:
    target_url: 10.10.10.20
    target_api: T-b3275b1c-8958-4190-9052-eb46b0bd09f8
    window_limit: 28G
    window_start: 1AM
    window_end: 7AM
    default_limit: 5M
    fb_url: 10.10.10.2
    api_token: T-91528421-fe42-47ee-bcb1-47eefb0a9220
- name: Delete connection to target FlashBlade system
  everpure.flashblade.purefb_connect:
    state: absent
    target_url: 10.10.10.20
    target_api: T-b3275b1c-8958-4190-9052-eb46b0bd09f8
    fb_url: 10.10.10.2
    api_token: T-91528421-fe42-47ee-bcb1-47eefb0a9220
"""

RETURN = r"""
"""

HAS_PYPURECLIENT = True
try:
    from pypureclient.flashblade import (
        Client,
        ArrayConnectionPost,
        TimeWindow,
        Throttle,
    )
except ImportError:
    HAS_PYPURECLIENT = False

from ansible.module_utils.basic import AnsibleModule, human_to_bytes
from ansible_collections.everpure.flashblade.plugins.module_utils.purefb import (
    get_system,
    purefb_argument_spec,
)
from ansible_collections.everpure.flashblade.plugins.module_utils.time_utils import (
    TimeConversionError,
    time_to_milliseconds,
)
from ansible_collections.everpure.flashblade.plugins.module_utils.version import (
    LooseVersion,
)
from ansible_collections.everpure.flashblade.plugins.module_utils.common import (
    absent_unless_one_object_name,
    context_not_in_fleet,
    get_error_message,
    get_rest_api_version,
    same_object_name,
)

CONTEXT_API_VERSION = "2.17"
# From REST 2.22 GET /arrays takes a fleet context.
ARRAY_CONTEXT_API_VERSION = "2.22"
# The type of the connection a fleet holds to each of its members
FLEET_CONNECTION_TYPE = "fleet-management"
FAN_IN_MAXIMUM = 5
FAN_OUT_MAXIMUM = 5


def _checked(module, res, what, remote=False):
    """Return a response that answered 200, or fail with the answer of the array

    A read of this array that is refused because the array named in context
    is not in the fleet says so. The array at I(target_url) is never sent a
    context, so its answers (remote) are reported as they are.
    """
    if res.status_code != 200:
        not_in_fleet = ""
        if not remote:
            not_in_fleet = context_not_in_fleet(res, module.params["context"])
        module.fail_json(
            msg=not_in_fleet
            or "Failed to read {0}. Error: {1}".format(what, get_error_message(res))
        )
    return res


def _remote_client(module):
    """Return a client for the array at I(target_url)"""
    if not module.params["target_api"]:
        # Only state=absent can come here: a connection that the other array
        # formed is known by the name of that array, not by its address
        module.fail_json(
            msg="target_api is required to identify a connection that was "
            "formed by the remote array"
        )
    try:
        remote_system = Client(
            target=module.params["target_url"], api_token=module.params["target_api"]
        )
    except Exception as exc:
        module.fail_json(
            msg="Failed to connect to remote array {0}. Error: {1}".format(
                module.params["target_url"], exc
            )
        )
    return remote_system


def _remote_array_name(module, remote_system):
    """Return the name of the array at I(target_url)"""
    res = _checked(
        module,
        remote_system.get_arrays(),
        "the array name from {0}".format(module.params["target_url"]),
        remote=True,
    )
    return list(res.items)[0].name


def _connection_key(module, remote_system, remote_array):
    """Create a connection key on the remote array and return it"""
    res = remote_system.post_array_connections_connection_key()
    if res.status_code != 200:
        module.fail_json(
            msg="Failed to create a connection key on remote array {0}. "
            "Error: {1}".format(remote_array, get_error_message(res))
        )
    return list(res.items)[0].connection_key


def _replication_connection(connection):
    """Say whether a connection can be the replication connection of the task

    An array lists the connection a fleet holds to a member next to the
    replication connections, with the type fleet-management. The module
    manages replication connections, so that one is never the connection of
    the task. A connection of any other type, or listed without a type, is
    taken as it always was.
    """
    return str(getattr(connection, "type", None)).lower() != FLEET_CONNECTION_TYPE


def _check_connected(module, blade):
    api_version = get_rest_api_version(blade)
    if (
        LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
        and module.params["context"]
    ):
        res = blade.get_array_connections(context_names=[module.params["context"]])
    else:
        res = blade.get_array_connections()
    connected_blades = list(_checked(module, res, "the array connections").items)
    for target in connected_blades:
        if not _replication_connection(target):
            continue
        if target.management_address is None:
            remote_array = _remote_array_name(module, _remote_client(module))
            if target.remote.name == remote_array:
                return target
        # A connection exists whatever its status: one that is incompatible
        # is still the connection to that address
        if target.management_address == module.params["target_url"]:
            return target
    return None


def _limit(value):
    """Return a bandwidth option in bytes, or None for no limit

    An option that is not given, or is 0, asks for no limit. The array keeps
    a 0 it is sent as a limit of 0, so a 0 is never sent"""
    if not value:
        return None
    return human_to_bytes(value) or None


def _update_body(current, new):
    """Return the body of an update: the fields that differ, and no others

    A field the task does not change is left out, so the update cannot write
    it. The array takes a window limit and its window only together, so they
    are sent, and removed, together.

    The array removes a limit only for an explicit null. The SDK models leave
    a field that is None out of a request, while a plain dict is sent as it
    is: so the body is a dict, with a null for what is removed"""
    body = dict(
        (field, new[field])
        for field in ("replication_addresses", "encrypted")
        if new[field] != current[field]
    )
    stored = current["throttle"]
    wanted = new["throttle"]
    throttle = {}
    if wanted["default_limit"] != stored["default_limit"]:
        throttle["default_limit"] = wanted["default_limit"]
    if [wanted[field] for field in ("window_limit", "start", "end")] != [
        stored[field] for field in ("window_limit", "start", "end")
    ]:
        throttle["window_limit"] = wanted["window_limit"]
        throttle["window"] = {"start": wanted["start"], "end": wanted["end"]}
    if throttle:
        body["throttle"] = throttle
    return body


def _as_models(body):
    """Return the body of an update as the SDK models

    For an update that removes nothing: the models leave a value that is
    not set out of the request, where a plain dict would send a null"""
    fields = dict(body)
    if "throttle" in fields:
        throttle = dict(fields["throttle"])
        if "window" in throttle:
            throttle["window"] = TimeWindow(**throttle["window"])
        fields["throttle"] = Throttle(**throttle)
    return ArrayConnectionPost(**fields)


def break_connection(module, blade, target_blade):
    """Break connection between arrays"""
    api_version = get_rest_api_version(blade)
    changed = True
    if target_blade.management_address is None:
        module.fail_json(
            msg="Disconnect can only happen from the array that formed the connection"
        )
    # Read in check mode too, so that it reports a refused read as the real
    # run does
    if (
        LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
        and module.params["context"]
    ):
        if LooseVersion(ARRAY_CONTEXT_API_VERSION) <= LooseVersion(api_version):
            res = blade.get_arrays(context_names=[module.params["context"]])
            source_blade = list(_checked(module, res, "the array name").items)[0].name
        else:
            # The read of the arrays takes no context yet. The connection
            # was read on the array named in context, so that is the array
            # it is removed from.
            source_blade = module.params["context"]
    else:
        res = blade.get_arrays()
        source_blade = list(_checked(module, res, "the array name").items)[0].name
    if not module.check_mode:
        if (
            LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
            and module.params["context"]
        ):
            res = blade.delete_array_connections(
                remote_names=[target_blade.remote.name],
                context_names=[module.params["context"]],
            )
        else:
            res = blade.delete_array_connections(
                remote_names=[target_blade.remote.name]
            )
        if res.status_code != 200:
            module.fail_json(
                msg="Failed to disconnect {0} from {1}. Error: {2}".format(
                    target_blade.remote.name, source_blade, get_error_message(res)
                )
            )
    module.exit_json(changed=changed)


def create_connection(module, blade):
    """Create connection between REST 2 capable arrays"""
    api_version = get_rest_api_version(blade)
    changed = True
    if (
        LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
        and module.params["context"]
    ):
        res = blade.get_array_connections(context_names=[module.params["context"]])
    else:
        res = blade.get_array_connections()
    res = _checked(module, res, "the array connections")
    if res.total_item_count >= FAN_OUT_MAXIMUM:
        module.fail_json(
            msg="FlashBlade fan-out maximum of {0} already reached".format(
                FAN_OUT_MAXIMUM
            )
        )
    remote_system = _remote_client(module)
    remote_array = _remote_array_name(module, remote_system)
    remote_conn_cnt = _checked(
        module,
        remote_system.get_array_connections(),
        "the array connections of remote array {0}".format(remote_array),
        remote=True,
    ).total_item_count
    if remote_conn_cnt >= FAN_IN_MAXIMUM:
        module.fail_json(
            msg="Remote array {0} already connected to {1} other array. Fan-In not supported".format(
                remote_array, remote_conn_cnt
            )
        )

    # A limit of 0 asks for no limit: a new connection has none, so nothing
    # is sent for it
    default_limit = _limit(module.params["default_limit"])
    window_limit = _limit(module.params["window_limit"])
    throttle = None
    if default_limit or window_limit:
        if window_limit:
            if not module.params["window_start"]:
                module.params["window_start"] = "12AM"
            if not module.params["window_end"]:
                module.params["window_end"] = "12AM"
            window = TimeWindow(
                start=time_to_milliseconds(module.params["window_start"]),
                end=time_to_milliseconds(module.params["window_end"]),
            )
        if window_limit and default_limit:
            throttle = Throttle(
                default_limit=default_limit,
                window_limit=window_limit,
                window=window,
            )
        elif window_limit and not default_limit:
            throttle = Throttle(
                window_limit=window_limit,
                window=window,
            )
        else:
            throttle = Throttle(
                default_limit=default_limit,
            )
    if not module.check_mode:
        # The connection key is created on the remote array, so it is
        # requested only when the connection is about to be made
        connection = dict(
            management_address=module.params["target_url"],
            replication_addresses=module.params["target_repl"],
            encrypted=module.params["encrypted"],
            connection_key=_connection_key(module, remote_system, remote_array),
        )
        if throttle is not None:
            connection["throttle"] = throttle
        connection_info = ArrayConnectionPost(**connection)
        if (
            LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
            and module.params["context"]
        ):
            res = blade.post_array_connections(
                array_connection=connection_info,
                context_names=[module.params["context"]],
            )
        else:
            res = blade.post_array_connections(array_connection=connection_info)
        if res.status_code != 200:
            module.fail_json(
                msg="Failed to connect to remote array {0}. Error: {1}".format(
                    remote_array, get_error_message(res)
                )
            )
    module.exit_json(changed=changed)


def update_connection(module, blade):
    """Update REST 2 based array connection"""
    changed = False
    api_version = get_rest_api_version(blade)
    remote_name = _remote_array_name(module, _remote_client(module))
    # Read the connection on the array that the lookup read and that the
    # change is sent to. The name is the one the array at target_url gives
    # itself. A filter quotes it and has no escape for a quote, reads a * in
    # it as a pattern and a name in parentheses as a list of names, so the
    # filter only narrows the answer: a name with a quote or a parenthesis
    # is left out of it, and only a connection to an array of that name,
    # letter case aside, is taken.
    kwargs = {}
    if not any(char in remote_name for char in "'()"):
        kwargs["filter"] = "remote.name='" + remote_name + "'"
    if (
        LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
        and module.params["context"]
    ):
        kwargs["context_names"] = [module.params["context"]]
    res = blade.get_array_connections(**kwargs)
    connections = [
        connection
        for connection in list(_checked(module, res, "the array connections").items)
        if same_object_name(
            getattr(getattr(connection, "remote", None), "name", None), remote_name
        )
        and _replication_connection(connection)
    ]
    # Two connected arrays can have names that differ in letter case only:
    # the connection to the array spelled as that array names itself is first
    connections.sort(key=lambda connection: connection.remote.name != remote_name)
    if not connections:
        module.fail_json(
            msg="No connection to remote array {0} found".format(remote_name)
        )
    remote_connection = connections[0]
    if remote_connection.management_address is None:
        module.fail_json(
            msg="Update can only happen from the array that formed the connection"
        )
    if module.params["encrypted"] != remote_connection.encrypted:
        if (
            LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
            and module.params["context"]
        ):
            res = blade.get_file_system_replica_links(
                context_names=[module.params["context"]]
            )
        else:
            res = blade.get_file_system_replica_links()
        if module.params["encrypted"]:
            res = _checked(module, res, "the file system replica links")
            if res.total_item_count != 0:
                module.fail_json(
                    msg="Cannot turn array connection encryption on if file system replica links exist"
                )
    current_connection = {
        "encrypted": remote_connection.encrypted,
        "replication_addresses": sorted(remote_connection.replication_addresses),
        "throttle": [],
    }
    current_connection["throttle"] = {
        "default_limit": remote_connection.throttle.default_limit,
        "window_limit": remote_connection.throttle.window_limit,
        "start": remote_connection.throttle.window.start,
        "end": remote_connection.throttle.window.end,
    }
    if module.params["encrypted"]:
        encryption = module.params["encrypted"]
    else:
        encryption = remote_connection.encrypted
    if module.params["target_repl"]:
        target_repl = sorted(module.params["target_repl"])
    else:
        target_repl = sorted(remote_connection.replication_addresses)
    # A limit of 0 asks for no limit, which the array lists as an unset
    # value. A limit the array stores as 0 is a limit like any other, so it
    # is removed too
    if module.params["default_limit"]:
        default_limit = _limit(module.params["default_limit"])
    else:
        default_limit = remote_connection.throttle.default_limit
    if module.params["window_limit"]:
        window_limit = _limit(module.params["window_limit"])
    else:
        window_limit = remote_connection.throttle.window_limit
    if module.params["window_limit"] and window_limit is None:
        # The window belongs to its limit and goes with it
        start = None
        end = None
    else:
        if module.params["window_start"]:
            start = time_to_milliseconds(module.params["window_start"])
        else:
            start = remote_connection.throttle.window.start
        if module.params["window_end"]:
            end = time_to_milliseconds(module.params["window_end"])
        else:
            end = remote_connection.throttle.window.end

    new_connection = {
        "encrypted": encryption,
        "replication_addresses": target_repl,
        "throttle": [],
    }
    new_connection["throttle"] = {
        "default_limit": default_limit,
        "window_limit": window_limit,
        "start": start,
        "end": end,
    }
    if new_connection != current_connection:
        changed = True
        if new_connection["throttle"] != current_connection["throttle"]:
            # The array refuses every change of the throttle, the removal of
            # a limit included, while bucket replica links exist
            if (
                LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
                and module.params["context"]
            ):
                res = blade.get_bucket_replica_links(
                    context_names=[module.params["context"]]
                )
            else:
                res = blade.get_bucket_replica_links()
            res = _checked(module, res, "the bucket replica links")
            if res.total_item_count != 0:
                module.fail_json(
                    msg="Cannot set throttling on an array connection if "
                    "bucket replica links exist"
                )
        # A limit the array holds and the task asks to be without
        removal = any(
            new_connection["throttle"][field] is None
            and current_connection["throttle"][field] is not None
            for field in ("default_limit", "window_limit", "start", "end")
        )
        if not module.check_mode:
            # Only what differs is sent
            connection_info = _update_body(current_connection, new_connection)
            if not removal:
                connection_info = _as_models(connection_info)
            if (
                LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
                and module.params["context"]
            ):
                res = blade.patch_array_connections(
                    remote_names=[remote_name],
                    array_connection=connection_info,
                    context_names=[module.params["context"]],
                )
            else:
                res = blade.patch_array_connections(
                    remote_names=[remote_name], array_connection=connection_info
                )
            if res.status_code != 200:
                module.fail_json(
                    msg="Failed to update connection to remote array {0}. Error: {1}".format(
                        remote_name, get_error_message(res)
                    )
                )
    module.exit_json(changed=changed)


def main():
    argument_spec = purefb_argument_spec()
    argument_spec.update(
        dict(
            state=dict(type="str", default="present", choices=["absent", "present"]),
            encrypted=dict(type="bool", default=False),
            target_url=dict(type="str", required=True),
            target_api=dict(type="str", no_log=True),
            target_repl=dict(type="list", elements="str"),
            default_limit=dict(type="str"),
            window_limit=dict(type="str"),
            window_start=dict(type="str"),
            window_end=dict(type="str"),
            context=dict(type="str", default=""),
        )
    )

    required_if = [("state", "present", ["target_api"])]

    module = AnsibleModule(
        argument_spec, required_if=required_if, supports_check_mode=True
    )

    if not HAS_PYPURECLIENT:
        module.fail_json(msg="py-pure-client sdk is required for this module")

    state = module.params["state"]
    if state == "absent" and not module.params["target_url"].strip():
        # No array has an empty address, so no connection is the one of the
        # task. Only that is decided here: target_url is an address, which
        # the module compares with the address of each connection.
        absent_unless_one_object_name(module, ["target_url"])
    # A disconnect uses neither the window times nor the bandwidth limits,
    # so they are checked for a connection that is created or updated only
    if state == "present":
        for option in ("window_start", "window_end"):
            if module.params[option]:
                try:
                    time_to_milliseconds(module.params[option])
                except TimeConversionError as exc:
                    module.fail_json(
                        msg="{0} {1} is not a valid time: {2}. Give the hour, "
                        "for example 1AM or 11PM".format(
                            option, module.params[option], exc
                        )
                    )
        for option in ("default_limit", "window_limit"):
            if module.params[option]:
                try:
                    human_to_bytes(module.params[option])
                except (ValueError, OverflowError):
                    module.fail_json(
                        msg="{0} {1} is not a valid size. Give the bytes as a "
                        "number, or a number with a B, K, M or G unit, for "
                        "example 5M or 28G".format(option, module.params[option])
                    )

    blade = get_system(module)
    api_version = get_rest_api_version(blade)
    if (
        LooseVersion(CONTEXT_API_VERSION) <= LooseVersion(api_version)
        and not module.params["context"]
    ):
        # If no context is provided set the context to the local array name
        fleet_res = blade.get_fleets()
        if fleet_res.status_code == 200 and list(fleet_res.items):
            module.params["context"] = list(
                _checked(module, blade.get_arrays(), "the array name").items
            )[0].name

    if state == "present" and module.params["default_limit"]:
        default_limit = human_to_bytes(module.params["default_limit"])
        if default_limit != 0 and not (5242880 <= default_limit <= 30064771072):
            module.fail_json(msg="Default Bandwidth must be between 5MB and 28GB")
    if state == "present" and module.params["window_limit"]:
        window_limit = human_to_bytes(module.params["window_limit"])
        if window_limit != 0 and not (5242880 <= window_limit <= 30064771072):
            module.fail_json(msg="Window Bandwidth must be between 5MB and 28GB")

    target_blade = _check_connected(module, blade)
    if state == "present" and not target_blade:
        create_connection(module, blade)
    elif state == "present" and target_blade:
        update_connection(module, blade)
    elif state == "absent" and target_blade:
        break_connection(module, blade, target_blade)

    module.exit_json(changed=False)


if __name__ == "__main__":
    main()
