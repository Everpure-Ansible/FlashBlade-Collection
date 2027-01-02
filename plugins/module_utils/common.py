# -*- coding: utf-8 -*-

# Copyright (c) 2024 Simon Dodsley, <simon@everpuredata.com>
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function

__metaclass__ = type

"""
This module adds shared functions for the FlashArray modules
"""

import platform
import os
import re
import time

from ansible.module_utils.common.process import get_bin_path
from ansible.module_utils.facts.utils import get_file_content

from ansible_collections.everpure.flashblade.plugins.module_utils.version import (
    LooseVersion,
)

# Realms arrived with REST 2.19; their read takes a fleet context from 2.24.
REALM_API_VERSION = "2.19"
REALM_CONTEXT_API_VERSION = "2.24"


def _findstr(text, match):
    """Find first line in text containing match string.

    Args:
        text: Multi-line text to search
        match: String to search for

    Returns:
        First line containing match, or None if not found
    """
    for line in text.splitlines():
        if match in line:
            return line
    return None


def remove_duplicates(items):
    """Remove duplicates from a list while preserving order.

    Args:
        items: List that may contain duplicates

    Returns:
        List with duplicates removed, order preserved
    """
    return list(dict.fromkeys(items))


def get_error_message(response, default="Unknown error"):
    """Safely extract error message from API response.

    Safely retrieves the first error message from a FlashBlade API response
    object, avoiding IndexError if the errors list is empty or missing.

    Args:
        response: API response object with potential errors attribute
        default: Default message to return if no error found (default: 'Unknown error')

    Returns:
        str: Message of the first error in response.errors that has one, or
        default if there is none. An error can come without a message: the
        SDK builds one for an answer with status 403 or 429 whose body has
        no message.

    Examples:
        >>> # Safe - handles empty errors list
        >>> res = blade.get_file_systems(names=['nonexistent'])
        >>> error_msg = get_error_message(res)
        >>> module.fail_json(msg=f"Failed to get filesystem: {error_msg}")
        >>>
        >>> # With custom default message
        >>> error_msg = get_error_message(res, "Operation failed")

    Note:
        This function prevents IndexError crashes that occur when accessing
        res.errors[0].message directly without checking if errors exist.
    """
    if hasattr(response, "errors") and response.errors:
        for error in list(response.errors):
            message = getattr(error, "message", None)
            if message:
                return message
    return default


def poll_until(fetch, finished, timeout, interval=10):
    """Poll ``fetch()`` until ``finished(result)`` is true or ``timeout`` passes.

    ``fetch`` is called at least once and its latest result is returned with a
    flag that says whether the wait ran out of time, so the caller can report
    the state the object was left in. The pause between polls never overruns
    the deadline.

    Args:
        fetch: Callable returning the current object (or None)
        finished: Callable taking that object and returning True when done
        timeout: Seconds to wait in total
        interval: Seconds between polls (default: 10)

    Returns:
        tuple: (last result, timed_out)
    """
    deadline = time.monotonic() + timeout
    while True:
        result = fetch()
        if finished(result):
            return result, False
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return result, True
        time.sleep(min(interval, remaining))


def _get_api_versions(blade, module=None):
    """Return the REST API versions the FlashBlade supports, as a list.

    The read is checked: it can raise, be answered with an error or list no
    version. Such a read fails the task with the reason, through ``module``
    or, when none is given, through the module that ``get_system()`` created
    the client for.

    A client that the caller created itself has no module. For it an error
    of the SDK is raised unchanged and an answer without versions raises
    ValueError with the reason, for the caller to report.

    Args:
        blade: FlashBlade client object
        module: Ansible module object to fail through (default: the module
            of the client)

    Returns:
        list: REST API versions, never empty
    """
    if module is None:
        # set by get_system() in purefb.py
        module = getattr(blade, "_ansible_module", None)
    try:
        res = blade.get_versions()
    except Exception as exc:
        if module is not None:
            detail = str(exc)
            if not detail.startswith(type(exc).__name__):
                detail = "{0}: {1}".format(type(exc).__name__, detail)
            module.fail_json(
                msg="Failed to read the REST API versions of the FlashBlade. "
                "Error: {0}".format(detail)
            )
        raise
    if res.status_code == 200:
        versions = [] if res.items is None else list(res.items)
        if versions:
            return versions
        detail = "The array listed no REST API version."
    else:
        detail = get_error_message(res)
    msg = "Failed to read the REST API versions of the FlashBlade. Error: {0}".format(
        detail
    )
    if module is not None:
        module.fail_json(msg=msg)
    raise ValueError(msg)


def context_not_in_fleet(response, context):
    """Say that the array named as context is not in the fleet, if that is
    why the array refused a request.

    The array answers a request whose context names no array of the fleet
    with the message "Cannot find array in fleet", whatever is read or
    written. An array that is in no fleet answers the same for every name
    but its own.

    Args:
        response: Answer of the array to a request sent with a context
        context: Name of the array that the task names in context

    Returns:
        str: "Array <context> named in context is not in the fleet. Error:
        <message of the array>", the message to fail the task with, or an
        empty string for any other answer and for a task without a context
    """
    if not context:
        return ""
    for error in getattr(response, "errors", None) or []:
        message = getattr(error, "message", None)
        if "cannot find array in fleet" in str(message).lower():
            return "Array {0} named in context is not in the fleet. Error: {1}".format(
                context, message
            )
    return ""


def _local_array_or_reason(blade, no_array):
    """Read the array that receives the requests.

    The array is asked about itself with one request, which carries no
    context. The answer is checked: the array can refuse the read or
    answer without an array.

    Args:
        blade: FlashBlade client object
        no_array: What to say for an answer that holds no array

    Returns:
        tuple: The array as the answer lists it and an empty string, or
        None and the reason why there is no array: the message of the
        array for a read it refused, else no_array.
    """
    res = blade.get_arrays()
    if res.status_code != 200:
        return None, get_error_message(res)
    items = list(res.items or [])
    if not items:
        return None, no_array
    return items[0], ""


def local_array_name(module, blade):
    """Return the name of the array that receives the requests, the
    context of a task that gives none.

    A module names the array itself as the context of a task without one
    when the array is a member of a fleet. The name is read with one
    request. A read that gives no array fails the task with the reason.

    Args:
        module: Ansible module object of the task
        blade: FlashBlade client object

    Returns:
        str: The name of the array, as the array gives it. An array that is
        reported without a name gives None, or the empty name it has: the
        task then has no context, and its requests go to the array that
        receives them, which is that array. A read that gives no array
        fails the task with "Failed to get the name of the array. Error:
        <reason>", the reason being the message of the array for a read it
        refused and "the array returned no array." for an answer that
        holds none.
    """
    array, reason = _local_array_or_reason(blade, "the array returned no array.")
    if reason:
        module.fail_json(
            msg="Failed to get the name of the array. Error: {0}".format(reason)
        )
        return None
    return getattr(array, "name", None)


def fail_if_realm_is_not_shown(
    module, blade, realm, what, api_version, context_kwargs=None
):
    """Fail a removing task when the realm it names is not shown to the
    identity of the task.

    The array answers "does not exist" for an object that is missing and
    for an object of a realm outside the scope of the identity of the task.
    A read of the realm by name tells the two apart: the array lists a realm
    outside that scope as nothing, and answers "does not exist" for a realm
    that does not exist. An object in a realm that is listed as nothing may
    exist, so the task cannot report that there is nothing to remove, and
    fails. A realm that is shown, or that does not exist, has no such
    object.

    A caller asks this only after the read of the object itself was
    answered with "does not exist", and only for a name that carries a
    realm: a bare name is not resolved to the realm of the identity. One
    request is sent, a read, so check mode and a real run agree.

    Args:
        module: Ansible module object of the task
        blade: FlashBlade client object
        realm: Name of the realm the task names, without the ``::`` that
            follows it. Empty for a name outside of any realm.
        what: The object of the task as the failure names it, such as
            ``Bucket realm1::bucket1``
        api_version: REST API version of the array
        context_kwargs: The fleet context of the task as the keyword
            arguments of a read, ``{"context_names": [...]}``, or nothing
            for a task without one

    Returns:
        bool: True when the realm was read and is shown or does not exist.
        False when nothing was read: the task names no realm, the array has
        no realms (REST API below 2.19), or the read of a realm cannot carry
        the fleet context of the task (REST API below 2.24). The task fails
        with "<what> cannot be looked up: realm <realm> is not shown to the
        identity of this task." for a realm that is listed as nothing, and
        with "Failed to get realm <realm>. Error: <message of the array>"
        for a read that is refused for another reason than "does not exist".
    """
    if not realm or LooseVersion(REALM_API_VERSION) > LooseVersion(api_version):
        return False
    kwargs = dict(context_kwargs or {})
    if kwargs and LooseVersion(REALM_CONTEXT_API_VERSION) > LooseVersion(api_version):
        return False
    res = blade.get_realms(names=[realm], **kwargs)
    if res.status_code == 200:
        # The items are read to their end: the SDK fetches a listing page by
        # page, and the length of its items says nothing of a later page.
        if not ([] if res.items is None else list(res.items)):
            module.fail_json(
                msg="{0} cannot be looked up: realm {1} is not shown to the "
                "identity of this task.".format(what, realm)
            )
            return False
        return True
    reason = get_error_message(res)
    if "does not exist" not in str(reason).lower():
        module.fail_json(
            msg="Failed to get realm {0}. Error: {1}".format(realm, reason)
        )
        return False
    return True


def _no_object_name_reason(value):
    """Say why a string cannot be the name of one object.

    Args:
        value: Value of an option, a string

    Returns:
        str: The reason, as the warnings give it, or an empty string for a
        value that can be the name of one object
    """
    name = value.strip()
    if not name:
        return "it is empty"
    if "," in name or "*" in name:
        return "the array reads a comma as a separator of names and * as a pattern"
    if any(ord(char) < 32 or ord(char) == 127 for char in name):
        return "it holds a control character"
    return ""


def _removing_task(module, removing):
    """Say whether a task removes something.

    Args:
        module: Ansible module object of the task
        removing: What the caller says, or None when it leaves that to the
            state of the task

    Returns:
        bool: removing when it is given, else True for state=absent
    """
    if removing is None:
        return module.params.get("state") == "absent"
    return bool(removing)


def one_object_name(value):
    """Return a value as the name of one object, or None when it cannot be
    one.

    The array ignores white space around a name. In a read it takes a comma
    in a name as a separator of names and, for most objects, ``*`` as a
    pattern, so such a value can be answered with objects the task does not
    name. A removing request refuses a pattern for nearly every object, but
    it drops an empty entry of a list, so ``name,`` removes ``name``, and
    for some objects it removes the first or every name of a list. No
    object has a name that is empty or holds a comma, ``*`` or a control
    character such as a line break. A task that removes takes ``name,`` for
    ``name`` as the array does, see ``removed_object_name()``.

    This is for the names of objects of the array only. A value in which a
    comma or ``*`` has a meaning of its own, such as a client pattern, a
    path, an address or a list of them, is not a name.

    Args:
        value: Value of an option, as the task gives it: a string, or None
            for an option that is not given

    Returns:
        str: The value without the white space around it, or None for a
        value that is None, empty, white space only, or that holds a comma,
        ``*`` or a control character

    Raises:
        TypeError: For a value that is neither a string nor None. A list of
            names is checked entry by entry, see
            ``drop_unless_one_object_name()``.
    """
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError(
            "The name of an object is a string, not {0}. The entries of a list "
            "are checked one by one.".format(type(value).__name__)
        )
    if _no_object_name_reason(value):
        return None
    return value.strip()


def _one_name_of_list(value):
    """Return the one name of a value that the array reads as a list of
    names with a single name in it.

    Args:
        value: Value of an option

    Returns:
        str: The name, without the white space around it, for a string that
        holds a comma and, split at its commas, exactly one entry that is
        not empty, when that entry can be the name of one object, see
        ``one_object_name()``. None for any other value.
    """
    if not isinstance(value, str) or "," not in value:
        return None
    names = [entry.strip() for entry in value.split(",") if entry.strip()]
    if len(names) != 1 or _no_object_name_reason(names[0]):
        return None
    return names[0]


def removed_object_name(value):
    """Return a value as the name of the one object that a removing task
    names, or None when it names no object or more than one.

    The array drops an empty entry of a list of names, in a read and in a
    removing request, so a name with a comma before or after it, such as
    ``name,``, is that name to the array. A removing task is read the same
    way: the stray comma is dropped and the task removes the object of the
    name that is left. A list of two or more names and a pattern stay the
    name of no object, as in ``one_object_name()``.

    Args:
        value: Value of an option, as the task gives it: a string, or None
            for an option that is not given

    Returns:
        str: The one name the value holds, without the white space around
        it and without its stray commas, or None for a value that
        ``one_object_name()`` gives None for once its stray commas are
        dropped

    Raises:
        TypeError: For a value that is neither a string nor None
    """
    name = _one_name_of_list(value)
    if name is not None:
        return name
    return one_object_name(value)


def use_removed_object_name(module, options, removing=None):
    """Give the options of a removing task that hold one name with a stray
    comma that name as their value.

    A removing task reads ``name,`` as ``name``, see
    ``removed_object_name()``. The object is read, compared and removed
    under that name, so the name replaces the value in module.params and
    every later use of the option has it. Any other value is left as it
    is: a name without a comma, also one with white space around it, a
    list of two or more names, a pattern and a value of commas only.
    Nothing is done for a task that does not remove.

    ``absent_unless_one_object_name()`` does this itself for the options it
    is given by name. A module calls this for the option whose value it
    splits into parts and checks as a mapping, before it splits the value.

    Args:
        module: Ansible module object of the task
        options: Name of the option or a list of such names, whose values
            are taken from module.params. A value that is no string, such
            as an option that is not given, is left as it is.
        removing: Whether the task removes what the options name. By
            default that is the case for state=absent. A module that
            removes on another state or option says so here.

    Raises:
        KeyError: For an option that the task does not have
    """
    if isinstance(options, str):
        options = [options]
    given = [(option, module.params[option]) for option in options]
    if not _removing_task(module, removing):
        return
    for option, value in given:
        name = _one_name_of_list(value)
        if name is not None:
            module.params[option] = name


def absent_unless_one_object_name(module, options, skip_empty=False, removing=None):
    """End a removing task without a change when a value cannot be the name
    of one object.

    A task that only removes something reports ok for what is not there.
    The object a value names is not there when no object can have that
    name, see ``one_object_name()``. For the first such value the task ends
    with ``changed=False`` after one warning that names the option, shows
    the value as given and says that nothing was removed.

    A value that holds one name with a stray comma, such as ``name,``, is
    that name, see ``removed_object_name()``: for an option given by name
    the name replaces the value in module.params, as
    ``use_removed_object_name()`` does, and the task goes on with it. A
    value of a mapping is not used as module.params holds it and is
    checked as it is given.

    The values alone decide this and nothing is read, so this is called
    before the array is contacted and before check mode is looked at:
    check mode and a real run agree. Nothing is done for a task that does
    not remove: there a value that is no name is left to the module.

    Args:
        module: Ansible module object of the task
        options: Name of the option to check or a list of such names, whose
            values are taken from module.params, or a mapping of option name
            to value for a value that is not used as module.params holds it,
            such as one part of a name. A value is one string. An option
            that is None is not given and is not checked.
        skip_empty: True when an empty string means that the option is not
            given, as for an option that addresses a default object or
            nothing when it is empty. By default an empty string is the
            name of no object and ends the task. A value of white space
            only ends the task either way.
        removing: Whether the task removes what the options name. By
            default that is the case for state=absent. A module that
            removes on another state or option says so here.

    Returns:
        None, when the task does not remove or every value given is the
        name of one object

    Raises:
        KeyError: For an option that the task does not have
        TypeError: For a value that is neither a string nor None
    """
    if isinstance(options, dict):
        given = list(options.items())
    else:
        if isinstance(options, str):
            options = [options]
        use_removed_object_name(module, options, removing=removing)
        given = [(option, module.params[option]) for option in options]
    if not _removing_task(module, removing):
        return
    for option, value in given:
        if value is None or (skip_empty and value == ""):
            continue
        if one_object_name(value) is not None:
            continue
        module.warn(
            "{0} {1!r} is not the name of one object: {2}. "
            "Nothing was removed.".format(option, value, _no_object_name_reason(value))
        )
        module.exit_json(changed=False)
        return


def drop_unless_one_object_name(module, option, values=None, removing=None):
    """Return the names a removing task lists in an option, without the
    entries that cannot be the name of one object.

    For an option that takes a list of names, such as the members to remove
    from something. An entry that no object can have as its name, see
    ``one_object_name()``, names nothing that is there, so it is left out
    and the other entries are removed. One warning names the option, shows
    the entries left out as given and says that nothing was removed for
    them. An entry that holds one name with a stray comma, such as
    ``name,``, is that name, see ``removed_object_name()``, and is not left
    out. Nothing is read and the task is not ended: a caller that is left
    with no name reports ``changed=False``.

    Args:
        module: Ansible module object of the task
        option: Name of the option, whose value is taken from module.params
        values: The list to check, when it is not used as module.params
            holds it
        removing: Whether the task removes what the option names. By
            default that is the case for state=absent. A module that
            removes on another state or option says so here.

    Returns:
        list: The entries that can be the name of one object, each without
        the white space and the stray commas around it, in the order given.
        The value as given,
        which can be None, for an option that is not given and for a task
        that does not remove.

    Raises:
        KeyError: For an option that the task does not have
        TypeError: For a value that is no list, or an entry that is neither
            a string nor None
    """
    if values is None:
        values = module.params[option]
    if values is None or not _removing_task(module, removing):
        return values
    if not isinstance(values, (list, tuple)):
        raise TypeError(
            "{0} is a list of names, not {1}.".format(option, type(values).__name__)
        )
    names = []
    left_out = {}
    for value in values:
        name = removed_object_name(value)
        if name is not None:
            names.append(name)
            continue
        reason = "it is empty" if value is None else _no_object_name_reason(value)
        left_out.setdefault(reason, []).append(repr(value))
    if left_out:
        module.warn(
            "{0} entries left out, none is the name of one object: {1}. "
            "Nothing was removed for them.".format(
                option,
                "; ".join(
                    "{0} ({1})".format(", ".join(entries), reason)
                    for reason, entries in left_out.items()
                ),
            )
        )
    return names


def same_object_name(first, second):
    """Say whether two names are the name of the same object.

    The array matches a name without regard to letter case and to white
    space around it, and returns the name as it is stored. Some removing
    requests refuse a name in another letter case although the read found
    the object, so an object is removed under the stored name: this finds
    the item of that name among the items a read returned.

    Args:
        first: A name, as the task gives it or as the array returns it
        second: The name to compare it with

    Returns:
        bool: True when both are the same name, letter case and white space
        around them aside. A name that is None or empty is the same as
        nothing.
    """
    if first is None or second is None:
        return False
    name = str(first).strip().lower()
    return bool(name) and name == str(second).strip().lower()


def get_filesystem(module, blade):
    """Get filesystem from FlashBlade.

    Retrieves a filesystem by name, with optional context support for
    multi-tenancy (API version 2.17+).

    Args:
        module: Ansible module object with params['name'] and optional params['context']
        blade: FlashBlade client object

    Returns:
        Filesystem object if found, None if the array answers that the
        filesystem does not exist

    Raises:
        AnsibleModule.fail_json: If the array refuses the read for any other
            reason. Such an answer is no proof that the filesystem is
            absent, so it is reported with the message of the array. A
            context that names no array of the fleet is reported as that.

    Note:
        The array answers the read of a missing name with "File system does
        not exist.". A refusal worded in any other way is no proof of
        absence, so the array is asked for a listing filtered by the name:
        the filesystem is absent only when the array answers that listing
        and it holds nothing. This is how a name that the array reads as a
        pattern, and that matches nothing, is found to be absent.

    Example:
        >>> fs = get_filesystem(module, blade)
        >>> if fs:
        >>>     print(fs.name)
    """
    CONTEXT_API_VERSION = "2.17"

    api_version = _get_api_versions(blade, module)
    name = module.params["name"]
    context = {}
    if CONTEXT_API_VERSION in api_version and module.params.get("context"):
        context = {"context_names": [module.params["context"]]}
    res = blade.get_file_systems(names=[name], **context)

    if res.status_code == 200:
        items = list(res.items)
        if items:
            return items[0]
        return None
    error = get_error_message(res)
    if "does not exist" in str(error).lower():
        return None
    not_in_fleet = ""
    if context:
        not_in_fleet = context_not_in_fleet(res, module.params["context"])
    if not_in_fleet:
        module.fail_json(msg=not_in_fleet)
        return None
    # A quote cannot be written inside the quoted value of a filter.
    if "'" not in name and "\\" not in name:
        listing = blade.get_file_systems(filter="name='{0}'".format(name), **context)
        if listing.status_code == 200 and not list(listing.items):
            return None
    module.fail_json(
        msg="Failed to read filesystem {0}. Error: {1}".format(name, error)
    )
    return None


def get_rest_api_version(blade, module=None):
    """Return the highest REST API version the FlashBlade supports as a string.

    Mirrors FlashArray's ``array.get_rest_version()``, which pypureclient does
    not expose for FlashBlade. ``blade.get_versions().items`` is the full list
    of supported versions; this helper picks the highest using LooseVersion
    ordering so the result can be fed straight into LooseVersion comparisons.

    A read of the versions that fails ends the task with the reason instead
    of a traceback, see ``_get_api_versions()``. ``module`` is only needed
    for a client that was not created by ``get_system()``.
    """

    versions = _get_api_versions(blade, module)
    return str(max(versions, key=LooseVersion))


def human_to_bytes(size):
    """Convert human-readable byte string to bytes.

    Converts strings with size suffixes (K, M, G, T, P, B) to integer bytes.

    Args:
        size: Human-readable size string (e.g., '2G', '30M', '512K')

    Returns:
        int: Number of bytes, or 0 if format is invalid

    Examples:
        >>> human_to_bytes('2G')
        2147483648
        >>> human_to_bytes('512M')
        536870912
        >>> human_to_bytes('1K')
        1024
    """
    bytes = size[:-1]
    unit = size[-1].upper()
    if bytes.isdigit():
        bytes = int(bytes)
        if unit == "P":
            bytes *= 1125899906842624
        elif unit == "T":
            bytes *= 1099511627776
        elif unit == "G":
            bytes *= 1073741824
        elif unit == "M":
            bytes *= 1048576
        elif unit == "K":
            bytes *= 1024
        elif unit == "B":
            bytes *= 1
        else:
            bytes = 0
    else:
        bytes = 0
    return bytes


def human_to_real(iops):
    """Convert human-readable IOPS string to real number.

    Converts strings with K (thousands) or M (millions) suffixes to integers.

    Args:
        iops: Human-readable IOPS string (e.g., '2K', '30M', '5000')

    Returns:
        int: Real number of IOPS, or 0 if format is invalid

    Examples:
        >>> human_to_real('2K')
        2000
        >>> human_to_real('30M')
        30000000
        >>> human_to_real('5000')
        5000
    """
    digit = iops[:-1]
    unit = iops[-1].upper()
    if unit.isdigit():
        digit = iops
    elif digit.isdigit():
        digit = int(digit)
        if unit == "M":
            digit *= 1000000
        elif unit == "K":
            digit *= 1000
        else:
            digit = 0
    else:
        digit = 0
    return digit


def get_local_tz(module, timezone="UTC"):
    """Get local timezone of the server running the module.

    Attempts to detect the system timezone using platform-specific methods.
    Falls back to UTC if detection fails or platform is unsupported.

    Supported platforms:
        - Linux (via timedatectl or /etc/timezone)
        - SunOS (via /etc/default/init)
        - Darwin/macOS (via systemsetup)
        - BSD variants (via /etc/timezone)
        - AIX 6.1+ (via /etc/environment)

    Args:
        module: Ansible module object for running commands and warnings
        timezone: Default timezone if detection fails (default: 'UTC')

    Returns:
        str: Timezone string (e.g., 'America/New_York', 'UTC')

    Note:
        Windows is not supported and will always return UTC.
        Linux has been tested; other operating systems should work but may
        fall back to UTC on failure.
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


def wait_for(
    module,
    probe,
    is_done,
    timeout,
    description,
    is_failed=None,
    detail=None,
    interval=5,
    max_interval=30,
    skip_in_check_mode=True,
):
    """Poll an array operation until it completes, or fail the module.

    Args:
        module: AnsibleModule instance
        probe: Callable taking no arguments that reads the current state of
            the resource and returns it. Returning None means the resource is
            absent, which is how waiting for a deletion is expressed.
        is_done: Callable taking the probed value, returning True when the
            operation has finished
        timeout: Maximum number of seconds to wait
        description: What is being waited for, phrased to follow "waiting
            for", e.g. "diagnostics run 3 to complete". Used in the timeout
            message
        is_failed: Optional callable taking the probed value and returning an
            error message when the operation has terminally failed, or a
            falsy value otherwise
        detail: Optional callable taking the probed value and returning extra
            diagnostics to append to the timeout message
        interval: Seconds to wait before the second probe
        max_interval: Ceiling for the interval as it backs off
        skip_in_check_mode: By default polls are skipped in check mode, on
            the basis that nothing was asked of the array so there is nothing
            to wait for. Set this to False to poll in check mode anyway.

    Returns:
        The value from the final probe, or None when the poll was skipped in
        check mode.

    Raises:
        Fails the module on a terminal failure or on timeout. Never returns a
        value that does not satisfy is_done.
    """
    if module.check_mode and skip_in_check_mode:
        return None

    deadline = time.monotonic() + timeout
    current_interval = interval
    while True:
        value = probe()
        if is_failed is not None:
            failure = is_failed(value)
            if failure:
                module.fail_json(
                    msg="Failed while waiting for {0}. Error: {1}".format(
                        description, failure
                    )
                )
                return value
        if is_done(value):
            return value
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(current_interval, remaining))
        current_interval = min(current_interval * 1.5, max_interval)

    message = "Timed out after {0} seconds waiting for {1}.".format(
        timeout, description
    )
    if detail is not None:
        extra = detail(value)
        if extra:
            message = "{0} Last reported: {1}".format(message, extra)
    module.fail_json(msg=message)
    return value
