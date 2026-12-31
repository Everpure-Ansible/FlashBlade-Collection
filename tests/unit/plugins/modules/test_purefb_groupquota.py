# Copyright: (c) 2026, Everpure Ansible Team <pure-ansible-team@everpuredata.com>
# GNU General Public License v3.0+ (see COPYING.GPLv3 or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Unit tests for purefb_groupquota module."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import sys
import multiprocessing
import ctypes
from fnmatch import fnmatchcase
from unittest.mock import Mock, call, patch, MagicMock

import pytest
import yaml

# Mock multiprocessing context for Windows
if sys.platform == "win32":
    original_get_context = multiprocessing.get_context

    def mock_get_context(method=None):
        if method == "fork":
            return original_get_context("spawn")
        return original_get_context(method)

    multiprocessing.get_context = mock_get_context

    # Mock ctypes LoadLibrary to prevent Windows errors
    original_load_library = ctypes.cdll.LoadLibrary

    def mock_load_library(name):
        if name is None or not isinstance(name, str):
            return MagicMock()
        try:
            return original_load_library(name)
        except (OSError, TypeError):
            return MagicMock()

    ctypes.cdll.LoadLibrary = mock_load_library

# Mock external dependencies before importing module
sys.modules["pypureclient"] = MagicMock()
sys.modules["pypureclient.flashblade"] = MagicMock()
sys.modules["urllib3"] = MagicMock()
sys.modules["distro"] = MagicMock()
# Mock Unix-specific modules for Windows compatibility
sys.modules["grp"] = MagicMock()
sys.modules["fcntl"] = MagicMock()
sys.modules["pwd"] = MagicMock()
sys.modules["syslog"] = MagicMock()
# Mock termios with required constants
mock_termios = MagicMock()
mock_termios.TCSAFLUSH = 2
sys.modules["termios"] = mock_termios
sys.modules["tty"] = MagicMock()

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

from plugins.module_utils.version import LooseVersion as RealLooseVersion
from plugins.modules.purefb_groupquota import (
    DOCUMENTATION,
    EXAMPLES,
    main,
)

MOD = "plugins.modules.purefb_groupquota"
TASK = "everpure.flashblade.purefb_groupquota"
GIB = 1024**3
GID = 1234
GROUP = "staff"
# A group name that a filter of the array cannot express.
QUOTED_GROUP = "o'brien"
# The group id the stand-in reports for a quota that was set by group name.
NAMED_GID = 2000
# The same leaf name in a realm, at the array level and in a second realm:
# three different file systems, each with its own quotas.
REALM_FS = "tenant1::projects"
ARRAY_FS = "projects"
OTHER_REALM_FS = "tenant2::projects"
FILE_SYSTEMS = (REALM_FS, ARRAY_FS, OTHER_REALM_FS)
SCOPES = [REALM_FS, ARRAY_FS]
LOCAL_ARRAY = "array1"
NO_FILE_SYSTEM = "File system does not exist."
NO_MATCH = "File system was not found."
ONE_AT_A_TIME = "Cannot process more than one File system at a time."
SYNTAX_ERROR = "Syntax error in query."
REFUSED = "Operation not permitted."
NO_NAME_SERVICE = (
    "Cannot manage quotas using group names without either the NFS directory "
    "service enabled or an Active Directory configuration created with "
    "service principal names for the NFS service."
)
ZERO_QUOTA = "Quota must be greater than zero."
NO_QUOTA = "Quota does not exist."


def _base_params(**overrides):
    params = {
        "name": REALM_FS,
        "state": "present",
        "quota": None,
        "gid": None,
        "gname": None,
        "context": "",
    }
    params.update(overrides)
    return params


def _module(check_mode=False, **overrides):
    module = Mock()
    module.params = _base_params(**overrides)
    module.check_mode = check_mode
    module.exit_json = Mock(side_effect=SystemExit)
    module.fail_json = Mock(side_effect=SystemExit)
    return module


def _response(items=None):
    res = Mock()
    res.status_code = 200
    res.items = items if items is not None else []
    res.total_item_count = len(res.items)
    return res


def _error(message):
    """An error answer: like the SDK's, it has no items to read."""
    res = Mock(spec=["status_code", "errors"])
    res.status_code = 400
    err = Mock()
    err.message = message
    res.errors = [err]
    return res


def _quota(fsys, group, size):
    """A group quota as the array returns it, named <file system>/<group>.

    The file system part carries the realm, for example
    tenant1::projects/1234. A quota set by group id has no group name.
    """
    item = Mock()
    item.name = "{0}/{1}".format(fsys, group)
    item.file_system.name = fsys
    item.group.id = group if isinstance(group, int) else NAMED_GID
    item.group.name = None if isinstance(group, int) else group
    item.quota = size
    item.usage = 0
    return item


def _twins(fsys, size=3 * GIB, group=GID):
    """Quotas of the same group on the namesakes of fsys in other scopes."""
    return {(name, group): size for name in FILE_SYSTEMS if name != fsys}


def _blade(quotas=None, file_systems=FILE_SYSTEMS, fleet=False):
    """A small stateful stand-in for the array.

    file_systems are the names GET /file-systems knows. Every other name is
    answered with an error, the bare leaf of a file system in a realm
    included. quotas maps (file system, gid or group name) to the quota in
    bytes. POST, PATCH and DELETE change that state so that a later GET reads
    it back. blade.fail maps get, post, patch or delete to the message the
    array refuses that request with (get is the quota read). A quota of 0 is
    refused.

    A name is read the way the array reads it. In the file system read a
    comma separates names and * makes a pattern. The quota read takes one
    file system and no pattern. Its filter compares a group name without
    regard to letter case, has no way to write a single quote inside the
    name and takes no negative number. A read finds a file system whatever
    the letter case of its name and whatever white space is around it; a
    delete takes the file system by the name the array has for it.
    """
    state = dict(quotas or {})
    blade = Mock()
    blade.quotas = state
    blade.fail = {}
    blade.logins = 0
    blade.get_fleets.return_value = _response(items=[Mock()] if fleet else [])
    local = Mock()
    local.name = LOCAL_ARRAY
    blade.get_arrays.return_value = _response(items=[local])

    def _group(kwargs):
        if "gids" in kwargs:
            return kwargs["gids"][0]
        return kwargs["group_names"][0]

    def _names(value):
        return [name.strip() for name in value.split(",") if name.strip()]

    def _get_file_systems(**kwargs):
        found = []
        for name in _names(kwargs["names"][0]):
            if "*" in name:
                matches = [
                    fsys
                    for fsys in file_systems
                    if fnmatchcase(fsys.lower(), name.lower())
                ]
                if not matches:
                    return _error(NO_MATCH)
            else:
                matches = [
                    fsys for fsys in file_systems if fsys.lower() == name.lower()
                ]
                if not matches:
                    return _error(NO_FILE_SYSTEM)
            found.extend(matches)
        items = []
        for name in found:
            fsys = Mock()
            fsys.name = name
            items.append(fsys)
        return _response(items=items)

    def _get(**kwargs):
        if "get" in blade.fail:
            return _error(blade.fail["get"])
        names = _names(kwargs["file_system_names"][0])
        if len(names) > 1:
            return _error(ONE_AT_A_TIME)
        known = [
            fsys for fsys in file_systems if names and fsys.lower() == names[0].lower()
        ]
        if not known:
            return _error(NO_FILE_SYSTEM)
        fsys = known[0]
        groups = [key[1] for key in state if key[0] == fsys]
        if "filter" in kwargs:
            field, value = kwargs["filter"].split("=", 1)
            if field == "group.id":
                if not value.isdigit():
                    return _error(SYNTAX_ERROR)
                groups = [group for group in groups if group == int(value)]
            else:
                wanted = value[1:-1]
                if "'" in wanted:
                    return _error(SYNTAX_ERROR)
                groups = [
                    group
                    for group in groups
                    if isinstance(group, str) and group.lower() == wanted.lower()
                ]
        return _response(
            items=[_quota(fsys, group, state[(fsys, group)]) for group in groups]
        )

    def _post(**kwargs):
        if "post" in blade.fail:
            return _error(blade.fail["post"])
        if kwargs["quota"]["quota"] == 0:
            return _error(ZERO_QUOTA)
        fsys = kwargs["file_system_names"][0]
        state[(fsys, _group(kwargs))] = kwargs["quota"]["quota"]
        return _response()

    def _patch(**kwargs):
        if "patch" in blade.fail:
            return _error(blade.fail["patch"])
        if kwargs["quota"]["quota"] == 0:
            return _error(ZERO_QUOTA)
        fsys = kwargs["file_system_names"][0]
        state[(fsys, _group(kwargs))] = kwargs["quota"]["quota"]
        return _response()

    def _delete(**kwargs):
        if "delete" in blade.fail:
            return _error(blade.fail["delete"])
        fsys = kwargs["file_system_names"][0]
        if fsys not in file_systems:
            return _error(NO_FILE_SYSTEM)
        if (fsys, _group(kwargs)) not in state:
            return _error(NO_QUOTA)
        del state[(fsys, _group(kwargs))]
        return _response()

    blade.get_file_systems.side_effect = _get_file_systems
    blade.get_quotas_groups.side_effect = _get
    blade.post_quotas_groups.side_effect = _post
    blade.patch_quotas_groups.side_effect = _patch
    blade.delete_quotas_groups.side_effect = _delete
    return blade


def _get_filesystem(module, blade):
    """What module_utils.common.get_filesystem does with the answer."""
    res = blade.get_file_systems(names=[module.params["name"]])
    if res.status_code == 200:
        items = list(res.items)
        if items:
            return items[0]
    return None


def _get_error_message(response):
    """What module_utils.common.get_error_message returns."""
    return response.errors[0].message


def _login(blade):
    """What get_system returns; the stand-in counts the logins."""
    blade.logins += 1
    return blade


def _run(module, blade, api_version="2.30", has_sdk=True):
    """Run main() with the module/blade stand-ins and the given REST version.

    Returns the AnsibleModule mock so the argument rules can be inspected.
    blade.logins counts the logins of the run.
    """
    with patch(MOD + ".AnsibleModule", return_value=module) as ansible_module, patch(
        MOD + ".get_system", side_effect=lambda _module: _login(blade)
    ), patch(MOD + ".get_rest_api_version", return_value=api_version), patch(
        MOD + ".LooseVersion", RealLooseVersion
    ), patch(
        MOD + ".HAS_PYPURECLIENT", has_sdk
    ), patch(
        MOD + ".GroupQuotaPost", side_effect=lambda **kw: kw
    ), patch(
        MOD + ".GroupQuotaPatch", side_effect=lambda **kw: kw
    ), patch(
        MOD + ".get_filesystem", side_effect=_get_filesystem
    ), patch(
        MOD + ".get_error_message", side_effect=_get_error_message
    ):
        with pytest.raises(SystemExit):
            main()
    return ansible_module


def _changed(module):
    """The changed flag of a run that ended without a failure."""
    module.fail_json.assert_not_called()
    module.exit_json.assert_called_once()
    return module.exit_json.call_args[1]["changed"]


def _failure(module):
    """The message of a run that failed."""
    module.exit_json.assert_not_called()
    module.fail_json.assert_called_once()
    return module.fail_json.call_args[1]["msg"]


def _no_write(blade):
    blade.post_quotas_groups.assert_not_called()
    blade.patch_quotas_groups.assert_not_called()
    blade.delete_quotas_groups.assert_not_called()


def _unchanged_with_one_warning(module):
    """The task ended ok and unchanged after one warning; returns its text."""
    module.fail_json.assert_not_called()
    module.exit_json.assert_called_once_with(changed=False)
    module.warn.assert_called_once()
    return module.warn.call_args[0][0]


def _not_contacted(blade):
    """The run ended before a login and before any request."""
    assert blade.logins == 0
    blade.get_fleets.assert_not_called()
    blade.get_arrays.assert_not_called()
    blade.get_file_systems.assert_not_called()
    blade.get_quotas_groups.assert_not_called()
    _no_write(blade)


class TestArguments:
    def test_argument_rules(self):
        module = _module(gid=GID, state="absent")
        ansible_module = _run(module, _blade())
        rules = ansible_module.call_args[1]
        assert rules["mutually_exclusive"] == [["gid", "gname"]]
        assert rules["required_one_of"] == [["gid", "gname"]]
        assert rules["required_if"] == [["state", "present", ["quota"]]]
        assert rules["supports_check_mode"] is True

    def test_sdk_missing(self):
        module = _module(gid=GID, quota="1G")
        blade = _blade()
        _run(module, blade, has_sdk=False)
        assert "py-pure-client" in _failure(module)
        blade.get_file_systems.assert_not_called()
        _no_write(blade)


class TestCreate:
    @pytest.mark.parametrize("fsys", SCOPES)
    def test_create_by_gid(self, fsys):
        """The quota goes to the named file system, namesakes are left alone."""
        blade = _blade(quotas=_twins(fsys))
        module = _module(name=fsys, gid=GID, quota="1G")
        _run(module, blade)
        assert _changed(module) is True
        blade.get_file_systems.assert_called_once_with(names=[fsys])
        blade.get_quotas_groups.assert_called_once_with(
            file_system_names=[fsys], filter="group.id=1234"
        )
        blade.post_quotas_groups.assert_called_once_with(
            file_system_names=[fsys], gids=[GID], quota={"quota": GIB}
        )
        expected = _twins(fsys)
        expected[(fsys, GID)] = GIB
        assert blade.quotas == expected
        blade.patch_quotas_groups.assert_not_called()
        blade.delete_quotas_groups.assert_not_called()

    @pytest.mark.parametrize("fsys", SCOPES)
    def test_create_twice(self, fsys):
        blade = _blade(quotas=_twins(fsys))
        first = _module(name=fsys, gid=GID, quota="1G")
        _run(first, blade)
        second = _module(name=fsys, gid=GID, quota="1G")
        _run(second, blade)
        assert _changed(first) is True
        assert _changed(second) is False
        blade.post_quotas_groups.assert_called_once()
        blade.patch_quotas_groups.assert_not_called()

    @pytest.mark.parametrize("fsys", SCOPES)
    def test_create_check_mode(self, fsys):
        blade = _blade(quotas=_twins(fsys))
        module = _module(check_mode=True, name=fsys, gid=GID, quota="1G")
        _run(module, blade)
        assert _changed(module) is True
        _no_write(blade)
        assert blade.quotas == _twins(fsys)

    def test_create_for_gid_zero(self):
        """gid 0 is a group like any other, not a missing value."""
        blade = _blade()
        module = _module(gid=0, quota="1G")
        _run(module, blade)
        assert _changed(module) is True
        blade.get_quotas_groups.assert_called_once_with(
            file_system_names=[REALM_FS], filter="group.id=0"
        )
        blade.post_quotas_groups.assert_called_once_with(
            file_system_names=[REALM_FS], gids=[0], quota={"quota": GIB}
        )

    @pytest.mark.parametrize("fsys", SCOPES)
    def test_create_by_group_name(self, fsys):
        blade = _blade()
        module = _module(name=fsys, gname=GROUP, quota="2G")
        _run(module, blade)
        assert _changed(module) is True
        # The group is looked for in the quotas of the file system.
        blade.get_quotas_groups.assert_called_once_with(file_system_names=[fsys])
        blade.post_quotas_groups.assert_called_once_with(
            file_system_names=[fsys], group_names=[GROUP], quota={"quota": 2 * GIB}
        )
        assert blade.quotas == {(fsys, GROUP): 2 * GIB}

    def test_create_refused_by_gid(self):
        blade = _blade()
        blade.fail["post"] = REFUSED
        module = _module(gid=GID, quota="1G")
        _run(module, blade)
        msg = _failure(module)
        assert REALM_FS in msg
        assert str(GID) in msg
        assert REFUSED in msg
        assert not blade.quotas

    def test_create_refused_by_group_name(self):
        """The array's reason for refusing a group name reaches the user."""
        blade = _blade()
        blade.fail["post"] = NO_NAME_SERVICE
        module = _module(gname=GROUP, quota="1G")
        _run(module, blade)
        msg = _failure(module)
        assert REALM_FS in msg
        assert GROUP in msg
        assert NO_NAME_SERVICE in msg
        assert not blade.quotas


class TestUpdate:
    @pytest.mark.parametrize("fsys", SCOPES)
    def test_update_by_gid(self, fsys):
        quotas = _twins(fsys)
        quotas[(fsys, GID)] = GIB
        blade = _blade(quotas=quotas)
        module = _module(name=fsys, gid=GID, quota="2G")
        _run(module, blade)
        assert _changed(module) is True
        blade.patch_quotas_groups.assert_called_once_with(
            file_system_names=[fsys], gids=[GID], quota={"quota": 2 * GIB}
        )
        expected = _twins(fsys)
        expected[(fsys, GID)] = 2 * GIB
        assert blade.quotas == expected
        blade.post_quotas_groups.assert_not_called()
        blade.delete_quotas_groups.assert_not_called()

    @pytest.mark.parametrize("fsys", SCOPES)
    def test_update_twice(self, fsys):
        quotas = _twins(fsys)
        quotas[(fsys, GID)] = GIB
        blade = _blade(quotas=quotas)
        first = _module(name=fsys, gid=GID, quota="2G")
        _run(first, blade)
        second = _module(name=fsys, gid=GID, quota="2G")
        _run(second, blade)
        assert _changed(first) is True
        assert _changed(second) is False
        blade.patch_quotas_groups.assert_called_once()

    @pytest.mark.parametrize("fsys", SCOPES)
    def test_namesake_quota_is_not_this_quota(self, fsys):
        """A different quota on a namesake is no reason to change this one."""
        quotas = _twins(fsys, size=5 * GIB)
        quotas[(fsys, GID)] = GIB
        blade = _blade(quotas=quotas)
        module = _module(name=fsys, gid=GID, quota="1G")
        _run(module, blade)
        assert _changed(module) is False
        _no_write(blade)

    def test_same_size_in_another_unit(self):
        blade = _blade(quotas={(REALM_FS, GID): GIB})
        module = _module(gid=GID, quota="1024M")
        _run(module, blade)
        assert _changed(module) is False
        _no_write(blade)

    @pytest.mark.parametrize("fsys", SCOPES)
    def test_update_check_mode(self, fsys):
        quotas = _twins(fsys)
        quotas[(fsys, GID)] = GIB
        blade = _blade(quotas=quotas)
        module = _module(check_mode=True, name=fsys, gid=GID, quota="2G")
        _run(module, blade)
        assert _changed(module) is True
        _no_write(blade)
        assert blade.quotas == quotas

    def test_unchanged_check_mode(self):
        blade = _blade(quotas={(REALM_FS, GID): GIB})
        module = _module(check_mode=True, gid=GID, quota="1G")
        _run(module, blade)
        assert _changed(module) is False
        _no_write(blade)

    def test_update_by_group_name(self):
        blade = _blade(quotas={(REALM_FS, GROUP): GIB})
        module = _module(gname=GROUP, quota="2G")
        _run(module, blade)
        assert _changed(module) is True
        blade.patch_quotas_groups.assert_called_once_with(
            file_system_names=[REALM_FS],
            group_names=[GROUP],
            quota={"quota": 2 * GIB},
        )
        assert blade.quotas == {(REALM_FS, GROUP): 2 * GIB}

    @pytest.mark.parametrize("group", [{"gid": GID}, {"gname": GROUP}])
    def test_update_refused(self, group):
        key = list(group.values())[0]
        blade = _blade(quotas={(REALM_FS, key): GIB})
        blade.fail["patch"] = REFUSED
        module = _module(quota="2G", **group)
        _run(module, blade)
        msg = _failure(module)
        assert REALM_FS in msg
        assert str(key) in msg
        assert REFUSED in msg
        assert blade.quotas == {(REALM_FS, key): GIB}


class TestDelete:
    @pytest.mark.parametrize("fsys", SCOPES)
    def test_delete_by_gid(self, fsys):
        quotas = _twins(fsys)
        quotas[(fsys, GID)] = GIB
        blade = _blade(quotas=quotas)
        module = _module(name=fsys, gid=GID, state="absent")
        _run(module, blade)
        assert _changed(module) is True
        blade.delete_quotas_groups.assert_called_once_with(
            file_system_names=[fsys], gids=[GID]
        )
        assert blade.quotas == _twins(fsys)
        blade.post_quotas_groups.assert_not_called()
        blade.patch_quotas_groups.assert_not_called()

    @pytest.mark.parametrize("fsys", SCOPES)
    def test_delete_twice(self, fsys):
        quotas = _twins(fsys)
        quotas[(fsys, GID)] = GIB
        blade = _blade(quotas=quotas)
        first = _module(name=fsys, gid=GID, state="absent")
        _run(first, blade)
        second = _module(name=fsys, gid=GID, state="absent")
        _run(second, blade)
        assert _changed(first) is True
        assert _changed(second) is False
        blade.delete_quotas_groups.assert_called_once()

    @pytest.mark.parametrize("fsys", SCOPES)
    def test_absent_leaves_namesake_quotas(self, fsys):
        """No quota on the named file system: the namesakes keep theirs."""
        blade = _blade(quotas=_twins(fsys))
        module = _module(name=fsys, gid=GID, state="absent")
        _run(module, blade)
        assert _changed(module) is False
        _no_write(blade)
        assert blade.quotas == _twins(fsys)

    @pytest.mark.parametrize("fsys", SCOPES)
    def test_delete_check_mode(self, fsys):
        quotas = _twins(fsys)
        quotas[(fsys, GID)] = GIB
        blade = _blade(quotas=quotas)
        module = _module(check_mode=True, name=fsys, gid=GID, state="absent")
        _run(module, blade)
        assert _changed(module) is True
        _no_write(blade)
        assert blade.quotas == quotas

    def test_delete_gid_zero(self):
        blade = _blade(quotas={(REALM_FS, 0): GIB, (REALM_FS, GID): GIB})
        module = _module(gid=0, state="absent")
        _run(module, blade)
        assert _changed(module) is True
        blade.delete_quotas_groups.assert_called_once_with(
            file_system_names=[REALM_FS], gids=[0]
        )
        assert blade.quotas == {(REALM_FS, GID): GIB}

    def test_delete_by_group_name(self):
        blade = _blade(quotas={(REALM_FS, GROUP): GIB})
        module = _module(gname=GROUP, state="absent")
        _run(module, blade)
        assert _changed(module) is True
        blade.delete_quotas_groups.assert_called_once_with(
            file_system_names=[REALM_FS], group_names=[GROUP]
        )
        assert not blade.quotas

    def test_delete_refused_by_gid(self):
        blade = _blade(quotas={(REALM_FS, GID): GIB})
        blade.fail["delete"] = REFUSED
        module = _module(gid=GID, state="absent")
        _run(module, blade)
        msg = _failure(module)
        assert REALM_FS in msg
        assert str(GID) in msg
        assert blade.quotas == {(REALM_FS, GID): GIB}

    def test_delete_refused_by_group_name(self):
        blade = _blade(quotas={(REALM_FS, GROUP): GIB})
        blade.fail["delete"] = REFUSED
        module = _module(gname=GROUP, state="absent")
        _run(module, blade)
        msg = _failure(module)
        assert REALM_FS in msg
        assert GROUP in msg
        assert REFUSED in msg
        assert blade.quotas == {(REALM_FS, GROUP): GIB}


class TestRefusedWrite:
    """A refused write names what was asked, the group and the array's reason"""

    # request, group of the task, the word for the request, the group as reported
    CASES = [
        ("post", {"gid": GID}, "create", "GID 1234"),
        ("post", {"gid": 0}, "create", "GID 0"),
        ("post", {"gname": GROUP}, "create", "groupname staff"),
        ("patch", {"gid": GID}, "update", "GID 1234"),
        ("patch", {"gid": 0}, "update", "GID 0"),
        ("patch", {"gname": GROUP}, "update", "groupname staff"),
        ("delete", {"gid": GID}, "delete", "GID 1234"),
        ("delete", {"gid": 0}, "delete", "GID 0"),
        ("delete", {"gname": GROUP}, "delete", "groupname staff"),
    ]

    @staticmethod
    def _refused(verb, group, name=REALM_FS, context="", message=REFUSED):
        """Run the task whose only write is verb, refused with message."""
        key = list(group.values())[0]
        quotas = {} if verb == "post" else {(name, key): GIB}
        blade = _blade(quotas=quotas)
        blade.fail[verb] = message
        module = _module(
            name=name,
            state="absent" if verb == "delete" else "present",
            quota=None if verb == "delete" else "2G",
            context=context,
            **group
        )
        _run(module, blade)
        getattr(blade, verb + "_quotas_groups").assert_called_once()
        assert blade.quotas == quotas
        return _failure(module)

    @pytest.mark.parametrize("verb, group, action, reported", CASES)
    @pytest.mark.parametrize("name", SCOPES)
    @pytest.mark.parametrize("context", ["", "array2"])
    def test_whole_message(self, verb, group, action, reported, name, context):
        msg = self._refused(verb, group, name=name, context=context)
        assert (
            msg
            == "Failed to {0} quota for {1} on filesystem {2}. Error: {3}".format(
                action, reported, name, REFUSED
            )
        )

    @pytest.mark.parametrize("verb", ["post", "patch", "delete"])
    def test_group_id_is_not_called_a_uid(self, verb):
        msg = self._refused(verb, {"gid": GID})
        assert "GID 1234" in msg
        assert "UID" not in msg
        assert "groupname" not in msg

    @pytest.mark.parametrize("verb", ["post", "patch", "delete"])
    def test_group_name_is_not_called_a_uid(self, verb):
        msg = self._refused(verb, {"gname": GROUP})
        assert "groupname staff" in msg
        assert "UID" not in msg
        assert "GID" not in msg

    @pytest.mark.parametrize("group", [{"gid": GID}, {"gname": GROUP}])
    @pytest.mark.parametrize("message", [REFUSED, NO_FILE_SYSTEM])
    def test_refused_delete_has_the_array_message(self, group, message):
        msg = self._refused("delete", group, message=message)
        assert msg.endswith(". Error: " + message)


class TestZeroQuota:
    """A quota of 0, which the array does not take, is refused by the module"""

    # Every one of these is 0 bytes; the last is rounded down to it.
    ZERO = ["0", "0M", "0G", "0T", "0.0000001M"]
    GROUPS = [{"gid": GID}, {"gid": 0}, {"gname": GROUP}]

    @staticmethod
    def _message(quota):
        return "quota {0} is not allowed: a quota must be greater than zero.".format(
            quota
        )

    @pytest.mark.parametrize("quota", ZERO)
    @pytest.mark.parametrize("group", GROUPS)
    @pytest.mark.parametrize("has_quota", [False, True])
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_refused_before_the_array_is_contacted(
        self, quota, group, has_quota, check_mode
    ):
        """The same failure for a create and an update, in check mode as well."""
        key = list(group.values())[0]
        quotas = {(REALM_FS, key): GIB} if has_quota else {}
        blade = _blade(quotas=quotas)
        module = _module(check_mode=check_mode, quota=quota, **group)
        _run(module, blade)
        assert _failure(module) == self._message(quota)
        _not_contacted(blade)
        assert blade.quotas == quotas

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_refused_before_the_file_system_is_looked_up(self, check_mode):
        blade = _blade()
        module = _module(
            check_mode=check_mode, name="tenant1::nosuch", gid=GID, quota="0M"
        )
        _run(module, blade)
        assert _failure(module) == self._message("0M")
        _not_contacted(blade)

    def test_name_is_checked_first(self):
        blade = _blade()
        module = _module(name="proj*", gid=GID, quota="0M")
        _run(module, blade)
        assert "is not the name of one filesystem" in _failure(module)
        _not_contacted(blade)

    @pytest.mark.parametrize("group", GROUPS)
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_absent_reads_no_quota(self, group, check_mode):
        """state absent takes no quota, so a 0 given with it is not looked at."""
        key = list(group.values())[0]
        blade = _blade(quotas={(REALM_FS, key): GIB})
        module = _module(check_mode=check_mode, state="absent", quota="0", **group)
        _run(module, blade)
        assert _changed(module) is True
        if check_mode:
            _no_write(blade)
            assert blade.quotas == {(REALM_FS, key): GIB}
        else:
            blade.delete_quotas_groups.assert_called_once()
            assert not blade.quotas

    def test_absent_without_a_quota_on_the_array(self):
        blade = _blade()
        module = _module(gid=GID, state="absent", quota="0")
        _run(module, blade)
        assert _changed(module) is False
        _no_write(blade)

    @pytest.mark.parametrize("quota, size", [("1", 1), ("0.5M", 512 * 1024)])
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_small_quota_is_taken(self, quota, size, check_mode):
        """Anything above 0 bytes is sent as before."""
        blade = _blade()
        module = _module(check_mode=check_mode, gid=GID, quota=quota)
        _run(module, blade)
        assert _changed(module) is True
        if check_mode:
            _no_write(blade)
        else:
            assert blade.post_quotas_groups.call_args[1]["quota"] == {"quota": size}


class TestQuotaIsASize:
    """A quota that is no size is refused by the module, with state present."""

    NO_SIZE = ["-1G", "-0", "abc", "", "10Gb", "5 apples"]
    GROUPS = [{"gid": GID}, {"gid": 0}, {"gname": GROUP}]

    @staticmethod
    def _message(quota):
        return (
            "quota {0} is not allowed: it is not a size. A quota is a number of "
            "bytes greater than zero, or such a number with a unit: K, M, G, T "
            "or P.".format(quota)
        )

    @pytest.mark.parametrize("quota", NO_SIZE)
    @pytest.mark.parametrize("group", GROUPS)
    @pytest.mark.parametrize("has_quota", [False, True])
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_refused_before_the_array_is_contacted(
        self, quota, group, has_quota, check_mode
    ):
        """The same failure for a create and an update, and check mode says
        what the real run does."""
        key = list(group.values())[0]
        quotas = {(REALM_FS, key): GIB} if has_quota else {}
        blade = _blade(quotas=quotas)
        module = _module(check_mode=check_mode, quota=quota, **group)
        _run(module, blade)
        assert _failure(module) == self._message(quota)
        _not_contacted(blade)
        assert blade.quotas == quotas

    @pytest.mark.parametrize("quota", NO_SIZE)
    @pytest.mark.parametrize("group", GROUPS)
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_absent_does_not_look_at_the_quota(self, quota, group, check_mode):
        key = list(group.values())[0]
        blade = _blade(quotas={(REALM_FS, key): GIB})
        module = _module(check_mode=check_mode, state="absent", quota=quota, **group)
        _run(module, blade)
        assert _changed(module) is True
        assert blade.quotas == ({(REALM_FS, key): GIB} if check_mode else {})

    @pytest.mark.parametrize("quota", NO_SIZE)
    def test_absent_without_a_quota_on_the_array(self, quota):
        blade = _blade()
        module = _module(gid=GID, state="absent", quota=quota)
        _run(module, blade)
        assert _changed(module) is False
        _no_write(blade)

    @pytest.mark.parametrize(
        "quota, size", [("1.5G", 3 * GIB // 2), ("1K", 1024), ("7", 7)]
    )
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_a_size_is_taken(self, quota, size, check_mode):
        blade = _blade()
        module = _module(check_mode=check_mode, gid=GID, quota=quota)
        _run(module, blade)
        assert _changed(module) is True
        if check_mode:
            _no_write(blade)
        else:
            assert blade.post_quotas_groups.call_args[1]["quota"] == {"quota": size}


def _missing(module, name, state):
    """What a task for a file system that is not there ends with."""
    if state == "absent":
        # A file system that is not there has no quota to delete
        assert _changed(module) is False
        module.warn.assert_not_called()
    else:
        assert _failure(module) == "Filesystem {0} does not exist.".format(name)


class TestFileSystem:
    @pytest.mark.parametrize("name", ["tenant1::nosuch", "nosuch", "norealm::projects"])
    @pytest.mark.parametrize("state", ["present", "absent"])
    def test_unknown_file_system(self, name, state):
        """An unknown file system or realm is settled before any quota request."""
        blade = _blade(quotas=_twins("none"))
        module = _module(name=name, gid=GID, quota="1G", state=state)
        _run(module, blade)
        _missing(module, name, state)
        blade.get_file_systems.assert_called_once_with(names=[name])
        blade.get_quotas_groups.assert_not_called()
        _no_write(blade)
        assert blade.quotas == _twins("none")

    @pytest.mark.parametrize("state", ["present", "absent"])
    def test_bare_name_is_not_resolved_to_a_realm(self, state):
        """The name is sent as given: the leaf of a realm file system is unknown."""
        quotas = {(REALM_FS, GID): GIB}
        blade = _blade(quotas=quotas, file_systems=(REALM_FS,))
        module = _module(name=ARRAY_FS, gid=GID, quota="2G", state=state)
        _run(module, blade)
        _missing(module, ARRAY_FS, state)
        blade.get_file_systems.assert_called_once_with(names=[ARRAY_FS])
        blade.get_quotas_groups.assert_not_called()
        _no_write(blade)
        assert blade.quotas == quotas

    @pytest.mark.parametrize("state", ["present", "absent"])
    def test_realm_name_is_not_stripped_to_the_array_level(self, state):
        """Only the array-level namesake exists: the realm name is unknown."""
        quotas = {(ARRAY_FS, GID): GIB}
        blade = _blade(quotas=quotas, file_systems=(ARRAY_FS,))
        module = _module(name=REALM_FS, gid=GID, quota="2G", state=state)
        _run(module, blade)
        _missing(module, REALM_FS, state)
        blade.get_file_systems.assert_called_once_with(names=[REALM_FS])
        _no_write(blade)
        assert blade.quotas == quotas


class TestRealmScopedAdministrator:
    """The answers an administrator whose access is limited to a realm gets."""

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_refused_fleet_read_adds_no_context(self, check_mode):
        """The fleet read is refused: its answer has no items to read."""
        blade = _blade()
        blade.get_fleets.return_value = _error(REFUSED)
        module = _module(check_mode=check_mode, gid=GID, quota="1G")
        _run(module, blade)
        assert _changed(module) is True
        blade.get_fleets.assert_called_once_with()
        blade.get_arrays.assert_not_called()
        assert module.params["context"] == ""
        blade.get_quotas_groups.assert_called_once_with(
            file_system_names=[REALM_FS], filter="group.id=1234"
        )
        if check_mode:
            _no_write(blade)
        else:
            blade.post_quotas_groups.assert_called_once_with(
                file_system_names=[REALM_FS], gids=[GID], quota={"quota": GIB}
            )

    @pytest.mark.parametrize("state", ["present", "absent"])
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_bare_name_of_an_array_level_namesake(self, state, check_mode):
        """A file system outside the realm is answered with an empty list.

        The array-level namesake exists and has a quota of its own, but the
        read of its name returns no items instead of an error.
        """
        quotas = {(REALM_FS, GID): GIB, (ARRAY_FS, GID): 3 * GIB}
        blade = _blade(quotas=quotas)
        blade.get_fleets.return_value = _error(REFUSED)
        blade.get_file_systems.side_effect = None
        blade.get_file_systems.return_value = _response()
        module = _module(
            check_mode=check_mode, name=ARRAY_FS, gid=GID, quota="2G", state=state
        )
        _run(module, blade)
        _missing(module, ARRAY_FS, state)
        blade.get_file_systems.assert_called_once_with(names=[ARRAY_FS])
        blade.get_quotas_groups.assert_not_called()
        _no_write(blade)
        assert blade.quotas == quotas


class TestContext:
    """context is the fleet context; it has nothing to do with the realm."""

    def test_no_fleet_sends_no_context(self):
        blade = _blade()
        module = _module(gid=GID, quota="1G")
        _run(module, blade)
        assert _changed(module) is True
        blade.get_fleets.assert_called_once_with()
        blade.get_arrays.assert_not_called()
        assert module.params["context"] == ""
        assert "context_names" not in blade.get_quotas_groups.call_args[1]
        assert "context_names" not in blade.post_quotas_groups.call_args[1]

    def test_fleet_member_defaults_to_the_local_array(self):
        blade = _blade(fleet=True)
        module = _module(gid=GID, quota="1G")
        _run(module, blade)
        assert _changed(module) is True
        assert module.params["context"] == LOCAL_ARRAY
        blade.get_quotas_groups.assert_called_once_with(
            file_system_names=[REALM_FS],
            filter="group.id=1234",
            context_names=[LOCAL_ARRAY],
        )
        blade.post_quotas_groups.assert_called_once_with(
            file_system_names=[REALM_FS],
            gids=[GID],
            quota={"quota": GIB},
            context_names=[LOCAL_ARRAY],
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("state", ["absent", "present"])
    def test_refused_read_of_the_array_name_fails_the_task(self, state, check_mode):
        """A member of a fleet, no context: the array does not say its name"""
        quotas = {(REALM_FS, GID): GIB}
        blade = _blade(quotas, fleet=True)
        blade.get_arrays.return_value = _error("Operation not permitted.")
        quota = "2G" if state == "present" else None
        module = _module(check_mode=check_mode, gid=GID, state=state, quota=quota)
        _run(module, blade)
        assert _failure(module) == (
            "Failed to get the name of the array. Error: Operation not permitted."
        )
        blade.get_file_systems.assert_not_called()
        blade.get_quotas_groups.assert_not_called()
        _no_write(blade)
        assert blade.quotas == quotas

    @pytest.mark.parametrize("state", ["absent", "present"])
    def test_fleet_member_that_lists_no_array_fails_the_task(self, state):
        quotas = {(REALM_FS, GID): GIB}
        blade = _blade(quotas, fleet=True)
        blade.get_arrays.return_value = _response(items=[])
        quota = "2G" if state == "present" else None
        module = _module(gid=GID, state=state, quota=quota)
        _run(module, blade)
        assert _failure(module) == (
            "Failed to get the name of the array. Error: the array returned "
            "no array."
        )
        blade.get_quotas_groups.assert_not_called()
        _no_write(blade)
        assert blade.quotas == quotas

    @pytest.mark.parametrize(
        "group,selector",
        [({"gid": GID}, {"gids": [GID]}), ({"gname": GROUP}, {"group_names": [GROUP]})],
    )
    def test_named_context_on_every_request(self, group, selector):
        key = list(group.values())[0]
        blade = _blade()

        create = _module(context="member2", quota="1G", **group)
        _run(create, blade)
        assert _changed(create) is True
        blade.post_quotas_groups.assert_called_once_with(
            file_system_names=[REALM_FS],
            quota={"quota": GIB},
            context_names=["member2"],
            **selector
        )

        update = _module(context="member2", quota="2G", **group)
        _run(update, blade)
        assert _changed(update) is True
        blade.patch_quotas_groups.assert_called_once_with(
            file_system_names=[REALM_FS],
            quota={"quota": 2 * GIB},
            context_names=["member2"],
            **selector
        )
        assert blade.quotas == {(REALM_FS, key): 2 * GIB}

        delete = _module(context="member2", state="absent", **group)
        _run(delete, blade)
        assert _changed(delete) is True
        blade.delete_quotas_groups.assert_called_once_with(
            file_system_names=[REALM_FS], context_names=["member2"], **selector
        )
        assert not blade.quotas

        for call in blade.get_quotas_groups.call_args_list:
            assert call[1]["context_names"] == ["member2"]
        blade.get_fleets.assert_not_called()

    @pytest.mark.parametrize("group", [{"gid": GID}, {"gname": GROUP}])
    def test_context_is_not_sent_before_rest_2_17(self, group):
        """The context names the array itself: its requests take none."""
        blade = _blade()

        create = _module(context=LOCAL_ARRAY, quota="1G", **group)
        _run(create, blade, api_version="2.16")
        update = _module(context=LOCAL_ARRAY, quota="2G", **group)
        _run(update, blade, api_version="2.16")
        delete = _module(context=LOCAL_ARRAY, state="absent", **group)
        _run(delete, blade, api_version="2.16")

        assert [_changed(create), _changed(update), _changed(delete)] == [True] * 3
        blade.get_fleets.assert_not_called()
        requests = (
            blade.get_quotas_groups.call_args_list
            + blade.post_quotas_groups.call_args_list
            + blade.patch_quotas_groups.call_args_list
            + blade.delete_quotas_groups.call_args_list
        )
        # one read per run and the three writes
        assert len(requests) == 6
        for call in requests:
            assert "context_names" not in call[1]

    @pytest.mark.parametrize("context", ["member2", ""])
    def test_group_name_read_takes_the_context(self, context):
        """The read of a group name has no filter, with or without context."""
        blade = _blade(quotas={(REALM_FS, GROUP): GIB})
        module = _module(context=context, gname=GROUP, quota="1G")
        _run(module, blade)
        assert _changed(module) is False
        expected = {"file_system_names": [REALM_FS]}
        if context:
            expected["context_names"] = [context]
        blade.get_quotas_groups.assert_called_once_with(**expected)
        _no_write(blade)


class TestNameIsOneFileSystem:
    """A name the array reads as a list or as a pattern is refused, unless
    the task only removes a quota: then there is nothing to remove."""

    NAMES = [
        REALM_FS + "," + ARRAY_FS,
        ARRAY_FS + "," + OTHER_REALM_FS,
        ARRAY_FS + ",",
        "," + REALM_FS,
        "proj*",
        "tenant1::proj*",
        "*",
    ]

    @pytest.mark.parametrize("name", NAMES)
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_refused_before_the_array_is_contacted(self, name, check_mode):
        quotas = {(fsys, GID): GIB for fsys in FILE_SYSTEMS}
        blade = _blade(quotas=quotas)
        module = _module(check_mode=check_mode, name=name, gid=GID, quota="2G")
        _run(module, blade)
        msg = _failure(module)
        assert msg.startswith("name {0} is not the name of one filesystem".format(name))
        assert "comma" in msg
        assert "pattern" in msg
        module.warn.assert_not_called()
        _not_contacted(blade)
        assert blade.quotas == quotas

    @pytest.mark.parametrize("name", [REALM_FS + "," + ARRAY_FS, "proj*"])
    def test_refused_for_a_group_name(self, name):
        quotas = {(fsys, GROUP): GIB for fsys in FILE_SYSTEMS}
        blade = _blade(quotas=quotas)
        module = _module(name=name, gname=GROUP, quota="2G")
        _run(module, blade)
        assert "is not the name of one filesystem" in _failure(module)
        _not_contacted(blade)
        assert blade.quotas == quotas

    @pytest.mark.parametrize("name", NAMES + ["", "   ", "proj*,", "projects\nother"])
    @pytest.mark.parametrize("group", [{"gid": GID}, {"gname": GROUP}])
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_absent_has_nothing_to_remove(self, name, group, check_mode):
        """No file system has such a name, so it has no quota to delete."""
        key = list(group.values())[0]
        quotas = {(fsys, key): GIB for fsys in FILE_SYSTEMS}
        blade = _blade(quotas=quotas)
        module = _module(
            check_mode=check_mode, name=name, quota="2G", state="absent", **group
        )
        _run(module, blade)
        warning = _unchanged_with_one_warning(module)
        assert "is not the name of one object" in warning
        assert warning.endswith("Nothing was removed.")
        _not_contacted(blade)
        assert blade.quotas == quotas

    @pytest.mark.parametrize(
        "name, shown",
        [
            ("proj*", "name 'proj*'"),
            ("tenant1::proj*", "name 'proj*'"),
            ("tenant*::projects", "realm of name 'tenant*'"),
            ("tenant1::", "name ''"),
            ("::projects", "realm of name ''"),
            ("tenant1,tenant2::projects", "realm of name 'tenant1,tenant2'"),
        ],
    )
    def test_absent_names_the_part_that_is_no_name(self, name, shown):
        """A name in a realm has two parts and each is the name of one object."""
        quotas = {(fsys, GID): GIB for fsys in FILE_SYSTEMS}
        blade = _blade(quotas=quotas)
        module = _module(name=name, gid=GID, state="absent")
        _run(module, blade)
        assert _unchanged_with_one_warning(module).startswith(shown + " is not")
        _not_contacted(blade)
        assert blade.quotas == quotas

    @pytest.mark.parametrize("fsys", FILE_SYSTEMS)
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_absent_takes_one_name(self, fsys, check_mode):
        """The realm separator is no list: the quota of that file system goes."""
        quotas = {(known, GID): GIB for known in FILE_SYSTEMS}
        blade = _blade(quotas=dict(quotas))
        module = _module(check_mode=check_mode, name=fsys, gid=GID, state="absent")
        _run(module, blade)
        assert _changed(module) is True
        module.warn.assert_not_called()
        if not check_mode:
            del quotas[(fsys, GID)]
        assert blade.quotas == quotas

    @pytest.mark.parametrize("fsys", FILE_SYSTEMS)
    def test_one_name_is_taken(self, fsys):
        """The realm separator is no list: a single name passes."""
        blade = _blade(quotas={(fsys, GID): GIB})
        module = _module(name=fsys, gid=GID, quota="1G")
        _run(module, blade)
        assert _changed(module) is False
        assert blade.logins == 1
        blade.get_file_systems.assert_called_once_with(names=[fsys])


class TestAbsentGroup:
    """state absent deletes the quota of the one group the task names."""

    QUOTAS = {
        (REALM_FS, GROUP): GIB,
        (REALM_FS, "students"): 2 * GIB,
        (REALM_FS, GID): 3 * GIB,
    }

    def test_module_runs_with_the_name_helpers_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        for helper in (
            "absent_unless_one_object_name",
            "one_object_name",
            "same_object_name",
        ):
            assert getattr(sys.modules[MOD], helper) is getattr(real_common, helper)

    @pytest.mark.parametrize(
        "gname",
        ["staff,students", "staff,", ",staff", "st*", "staff*", "*", "", "  ", "a\nb"],
    )
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_name_of_no_group_ends_the_removal_unchanged(self, gname, check_mode):
        """Also a pattern that matches one group: the task does not name it."""
        blade = _blade(quotas=self.QUOTAS)
        module = _module(check_mode=check_mode, gname=gname, state="absent")
        _run(module, blade)
        warning = _unchanged_with_one_warning(module)
        assert warning.startswith("gname {0!r} is not the name of one".format(gname))
        _not_contacted(blade)
        assert blade.quotas == self.QUOTAS

    @pytest.mark.parametrize("gname", ["staff,students", "staff,", "st*", "*"])
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_only_a_removing_task_is_settled_by_the_group_name(self, gname, check_mode):
        """state present looks for such a name among the quotas, as before."""
        blade = _blade(quotas=self.QUOTAS)
        module = _module(check_mode=check_mode, gname=gname, quota="1G")
        _run(module, blade)
        assert _changed(module) is True
        module.warn.assert_not_called()
        blade.get_quotas_groups.assert_called_once_with(file_system_names=[REALM_FS])
        if not check_mode:
            assert blade.post_quotas_groups.call_args[1]["group_names"] == [gname]

    @pytest.mark.parametrize("gname", ["staff", " staff ", "staff  "])
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_white_space_around_the_group_name_is_ignored(self, gname, check_mode):
        blade = _blade(quotas=self.QUOTAS)
        module = _module(check_mode=check_mode, gname=gname, state="absent")
        _run(module, blade)
        assert _changed(module) is True
        module.warn.assert_not_called()
        if check_mode:
            _no_write(blade)
            assert blade.quotas == self.QUOTAS
        else:
            blade.delete_quotas_groups.assert_called_once_with(
                file_system_names=[REALM_FS], group_names=["staff"]
            )
            assert (REALM_FS, GROUP) not in blade.quotas
            assert len(blade.quotas) == 2

    def test_white_space_around_the_group_name_stays_with_state_present(self):
        blade = _blade(quotas=self.QUOTAS)
        module = _module(gname=" staff ", quota="1G")
        _run(module, blade)
        assert _changed(module) is True
        assert blade.post_quotas_groups.call_args[1]["group_names"] == [" staff "]

    @pytest.mark.parametrize("name", ["TENANT1::PROJECTS", " tenant1::projects "])
    @pytest.mark.parametrize("group", [{"gid": GID}, {"gname": GROUP}])
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_quota_goes_under_the_name_the_array_has_for_the_file_system(
        self, name, group, check_mode
    ):
        key = list(group.values())[0]
        blade = _blade(quotas=self.QUOTAS)
        module = _module(check_mode=check_mode, name=name, state="absent", **group)
        _run(module, blade)
        assert _changed(module) is True
        module.warn.assert_not_called()
        blade.get_file_systems.assert_called_once_with(names=[name])
        assert blade.get_quotas_groups.call_args[1]["file_system_names"] == [REALM_FS]
        if check_mode:
            _no_write(blade)
            assert blade.quotas == self.QUOTAS
        else:
            request = blade.delete_quotas_groups.call_args[1]
            assert request["file_system_names"] == [REALM_FS]
            assert (REALM_FS, key) not in blade.quotas
            assert len(blade.quotas) == 2

    def test_file_system_named_in_another_form_keeps_the_name_of_the_task(self):
        """Only letter case and white space are taken from the array."""
        blade = _blade(quotas={(REALM_FS, GID): GIB})
        leaf = Mock()
        leaf.name = ARRAY_FS
        blade.get_file_systems.side_effect = None
        blade.get_file_systems.return_value = _response(items=[leaf])
        module = _module(name=REALM_FS, gid=GID, state="absent")
        _run(module, blade)
        assert _changed(module) is True
        blade.delete_quotas_groups.assert_called_once_with(
            file_system_names=[REALM_FS], gids=[GID]
        )

    def test_file_system_name_is_sent_as_given_with_state_present(self):
        blade = _blade(quotas={})
        module = _module(name="TENANT1::PROJECTS", gid=GID, quota="1G")
        _run(module, blade)
        assert _changed(module) is True
        request = blade.post_quotas_groups.call_args[1]
        assert request["file_system_names"] == ["TENANT1::PROJECTS"]

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_group_name_in_another_letter_case_is_sent_as_given(self, check_mode):
        """A quota whose group differs from gname in letter case only is
        taken for the quota of the task, and the delete names the group as
        the task does."""
        blade = _blade(quotas={(REALM_FS, "Staff"): GIB})
        blade.delete_quotas_groups.side_effect = None
        blade.delete_quotas_groups.return_value = _response()
        module = _module(check_mode=check_mode, gname="staff", state="absent")
        _run(module, blade)
        assert _changed(module) is True
        if check_mode:
            _no_write(blade)
        else:
            blade.delete_quotas_groups.assert_called_once_with(
                file_system_names=[REALM_FS], group_names=["staff"]
            )

    def test_the_given_spelling_is_deleted_where_both_exist(self):
        blade = _blade(quotas={(REALM_FS, "Staff"): GIB, (REALM_FS, "staff"): GIB})
        module = _module(gname="staff", state="absent")
        _run(module, blade)
        assert _changed(module) is True
        assert blade.quotas == {(REALM_FS, "Staff"): GIB}


class TestRefusedQuotaRead:
    """Only an answered read can say that the group has no quota."""

    GROUPS = [({"gid": GID}, "GID 1234"), ({"gname": GROUP}, "groupname staff")]

    @pytest.mark.parametrize("group,label", GROUPS)
    @pytest.mark.parametrize("fsys", SCOPES)
    @pytest.mark.parametrize("state", ["present", "absent"])
    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("message", [REFUSED, NO_FILE_SYSTEM])
    def test_refused_read_fails(self, group, label, fsys, state, check_mode, message):
        key = list(group.values())[0]
        quotas = {(fsys, key): GIB}
        blade = _blade(quotas=quotas)
        blade.fail["get"] = message
        module = _module(
            check_mode=check_mode, name=fsys, quota="2G", state=state, **group
        )
        _run(module, blade)
        assert _failure(module) == (
            "Failed to read quota for {0} on filesystem {1}. Error: {2}".format(
                label, fsys, message
            )
        )
        blade.get_quotas_groups.assert_called_once()
        _no_write(blade)
        assert blade.quotas == quotas

    @pytest.mark.parametrize("state", ["present", "absent"])
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_group_id_the_filter_cannot_express(self, state, check_mode):
        """The array answers a negative group id with a syntax error."""
        blade = _blade()
        module = _module(check_mode=check_mode, gid=-1, quota="1G", state=state)
        _run(module, blade)
        assert _failure(module) == (
            "Failed to read quota for GID -1 on filesystem tenant1::projects. "
            "Error: Syntax error in query."
        )
        blade.get_quotas_groups.assert_called_once_with(
            file_system_names=[REALM_FS], filter="group.id=-1"
        )
        _no_write(blade)

    def test_refused_read_with_context(self):
        blade = _blade(quotas={(REALM_FS, GID): GIB})
        blade.fail["get"] = "Cannot find array in fleet"
        module = _module(context="member2", gid=GID, state="absent")
        _run(module, blade)
        assert _failure(module).endswith("Error: Cannot find array in fleet")
        blade.get_quotas_groups.assert_called_once_with(
            file_system_names=[REALM_FS],
            filter="group.id=1234",
            context_names=["member2"],
        )
        _no_write(blade)

    @pytest.mark.parametrize("group", [{"gid": GID}, {"gname": GROUP}])
    def test_answered_read_without_a_quota_is_no_failure(self, group):
        blade = _blade(quotas=_twins(REALM_FS))
        module = _module(state="absent", **group)
        _run(module, blade)
        assert _changed(module) is False
        _no_write(blade)


class TestGroupName:
    """A group given by name is matched in the quotas the array returns."""

    @pytest.mark.parametrize("fsys", SCOPES)
    def test_create_twice_with_a_single_quote(self, fsys):
        blade = _blade(quotas=_twins(fsys))
        first = _module(name=fsys, gname=QUOTED_GROUP, quota="1G")
        _run(first, blade)
        second = _module(name=fsys, gname=QUOTED_GROUP, quota="1G")
        _run(second, blade)
        assert _changed(first) is True
        assert _changed(second) is False
        blade.post_quotas_groups.assert_called_once_with(
            file_system_names=[fsys],
            group_names=[QUOTED_GROUP],
            quota={"quota": GIB},
        )
        for call in blade.get_quotas_groups.call_args_list:
            assert call[1] == {"file_system_names": [fsys]}
        expected = _twins(fsys)
        expected[(fsys, QUOTED_GROUP)] = GIB
        assert blade.quotas == expected
        blade.patch_quotas_groups.assert_not_called()

    @pytest.mark.parametrize("fsys", SCOPES)
    def test_update_twice_with_a_single_quote(self, fsys):
        blade = _blade(quotas={(fsys, QUOTED_GROUP): GIB, (fsys, GROUP): GIB})
        first = _module(name=fsys, gname=QUOTED_GROUP, quota="2G")
        _run(first, blade)
        second = _module(name=fsys, gname=QUOTED_GROUP, quota="2G")
        _run(second, blade)
        assert _changed(first) is True
        assert _changed(second) is False
        blade.patch_quotas_groups.assert_called_once_with(
            file_system_names=[fsys],
            group_names=[QUOTED_GROUP],
            quota={"quota": 2 * GIB},
        )
        assert blade.quotas == {(fsys, QUOTED_GROUP): 2 * GIB, (fsys, GROUP): GIB}
        blade.post_quotas_groups.assert_not_called()

    @pytest.mark.parametrize("fsys", SCOPES)
    def test_delete_twice_with_a_single_quote(self, fsys):
        blade = _blade(quotas={(fsys, QUOTED_GROUP): GIB, (fsys, GROUP): GIB})
        first = _module(name=fsys, gname=QUOTED_GROUP, state="absent")
        _run(first, blade)
        second = _module(name=fsys, gname=QUOTED_GROUP, state="absent")
        _run(second, blade)
        assert _changed(first) is True
        assert _changed(second) is False
        blade.delete_quotas_groups.assert_called_once_with(
            file_system_names=[fsys], group_names=[QUOTED_GROUP]
        )
        assert blade.quotas == {(fsys, GROUP): GIB}

    @pytest.mark.parametrize(
        "args,changed",
        [
            ({"quota": "1G"}, False),
            ({"quota": "2G"}, True),
            ({"state": "absent"}, True),
        ],
    )
    def test_check_mode_with_a_single_quote(self, args, changed):
        quotas = {(REALM_FS, QUOTED_GROUP): GIB}
        blade = _blade(quotas=quotas)
        module = _module(check_mode=True, gname=QUOTED_GROUP, **args)
        _run(module, blade)
        assert _changed(module) is changed
        _no_write(blade)
        assert blade.quotas == quotas

    @pytest.mark.parametrize("state,changed", [("present", True), ("absent", False)])
    def test_other_groups_are_not_this_group(self, state, changed):
        """Quotas by group id, of other groups and of a namesake do not count."""
        quotas = {
            (REALM_FS, GID): GIB,
            (REALM_FS, 0): GIB,
            (REALM_FS, "staff2"): GIB,
            (REALM_FS, "students"): GIB,
            (ARRAY_FS, GROUP): GIB,
        }
        blade = _blade(quotas=quotas)
        module = _module(check_mode=True, gname=GROUP, quota="1G", state=state)
        _run(module, blade)
        assert _changed(module) is changed
        _no_write(blade)

    @pytest.mark.parametrize("state,changed", [("present", True), ("absent", False)])
    def test_group_name_is_no_pattern(self, state, changed):
        blade = _blade(quotas={(REALM_FS, GROUP): GIB})
        module = _module(check_mode=True, gname="st*", quota="1G", state=state)
        _run(module, blade)
        assert _changed(module) is changed
        _no_write(blade)

    def test_letter_case_of_the_group_name(self):
        """A group stored in another letter case is the same group."""
        blade = _blade(quotas={(REALM_FS, "Staff"): GIB, (REALM_FS, "o'Brien"): GIB})
        same = _module(gname="staff", quota="1G")
        _run(same, blade)
        assert _changed(same) is False
        _no_write(blade)
        quoted = _module(gname="O'BRIEN", quota="1G")
        _run(quoted, blade)
        assert _changed(quoted) is False
        _no_write(blade)
        update = _module(gname="STAFF", quota="2G")
        _run(update, blade)
        assert _changed(update) is True
        # The request carries the name as the task gives it.
        blade.patch_quotas_groups.assert_called_once_with(
            file_system_names=[REALM_FS],
            group_names=["STAFF"],
            quota={"quota": 2 * GIB},
        )

    @pytest.mark.parametrize("order", [("Staff", "staff"), ("staff", "Staff")])
    def test_the_given_spelling_is_preferred(self, order):
        """Two groups that differ in letter case only: each has its quota."""
        sizes = {"Staff": GIB, "staff": 2 * GIB}
        blade = _blade(quotas={(REALM_FS, group): sizes[group] for group in order})
        lower = _module(gname="staff", quota="2G")
        _run(lower, blade)
        upper = _module(gname="Staff", quota="1G")
        _run(upper, blade)
        assert _changed(lower) is False
        assert _changed(upper) is False
        _no_write(blade)

    def test_group_is_found_among_many_quotas(self):
        quotas = {(REALM_FS, gid): GIB for gid in range(1500)}
        quotas.update({(REALM_FS, "group{0}".format(num)): GIB for num in range(1500)})
        quotas[(REALM_FS, QUOTED_GROUP)] = 2 * GIB
        blade = _blade(quotas=quotas)
        module = _module(gname=QUOTED_GROUP, quota="2G")
        _run(module, blade)
        assert _changed(module) is False
        blade.get_quotas_groups.assert_called_once_with(file_system_names=[REALM_FS])
        _no_write(blade)

    @pytest.mark.parametrize("named,changed", [(True, False), (False, True)])
    def test_quota_without_a_group_name_is_skipped(self, named, changed):
        """An entry with no group, or no group name, is not a match."""
        items = [Mock(spec=["name", "quota"]), _quota(REALM_FS, GID, 5 * GIB)]
        if named:
            items.append(_quota(REALM_FS, GROUP, GIB))
        blade = _blade()
        blade.get_quotas_groups.side_effect = None
        blade.get_quotas_groups.return_value = _response(items=items)
        module = _module(check_mode=True, gname=GROUP, quota="1G")
        _run(module, blade)
        assert _changed(module) is changed
        _no_write(blade)

    def test_answer_is_read_as_an_iterator(self):
        """The items of an answer can be read once, they are no list."""
        res = _response()
        res.items = iter(
            [_quota(REALM_FS, "students", 5 * GIB), _quota(REALM_FS, GROUP, GIB)]
        )
        res.total_item_count = 2
        blade = _blade()
        blade.get_quotas_groups.side_effect = None
        blade.get_quotas_groups.return_value = res
        module = _module(gname=GROUP, quota="1G")
        _run(module, blade)
        assert _changed(module) is False
        _no_write(blade)


class TestDocumentation:
    def test_name_documents_the_realm_form(self):
        name = yaml.safe_load(DOCUMENTATION)["options"]["name"]
        text = " ".join(name["description"])
        assert "C(realm::name)" in text
        assert "realm-scoped administrator" in text

    def test_name_documents_the_refused_forms(self):
        name = yaml.safe_load(DOCUMENTATION)["options"]["name"]
        text = " ".join(name["description"])
        assert "comma" in text
        assert "C(*)" in text
        assert "refused" in text

    def test_examples_include_a_file_system_in_a_realm(self):
        tasks = [task[TASK] for task in yaml.safe_load(EXAMPLES)]
        assert [task for task in tasks if "::" in task["name"]]
        assert [task for task in tasks if "::" not in task["name"]]

    def test_examples_follow_the_argument_rules(self):
        for task in yaml.safe_load(EXAMPLES):
            args = task[TASK]
            assert ("gid" in args) != ("gname" in args), task["name"]
            if args.get("state", "present") == "present":
                assert "quota" in args, task["name"]


class TestContextOnAnArrayWithoutFleets:
    """Below REST 2.17 an array has no fleets and no request carries a context.

    Every request of the task is carried out on the array that receives it.
    A context that names that array asks for just that. A context that names
    another array fails the task, whatever its state and in check mode,
    before the file system or a quota is read and before anything is written.
    """

    NO_FLEET = (
        "Array {0} named in context is not in the fleet. Error: Purity//FB on "
        "array array1 (REST API version {1}) has no fleets, which start with "
        "REST API version 2.17."
    )
    # the task, the quotas the file system has, the request that changes them
    TASKS = [
        ({"gid": GID, "quota": "1G"}, {}, "post_quotas_groups"),
        ({"gname": GROUP, "quota": "1G"}, {}, "post_quotas_groups"),
        ({"gid": GID, "quota": "2G"}, {(REALM_FS, GID): GIB}, "patch_quotas_groups"),
        (
            {"gname": GROUP, "quota": "2G"},
            {(REALM_FS, GROUP): GIB},
            "patch_quotas_groups",
        ),
        ({"gid": GID, "quota": "1G"}, {(REALM_FS, GID): GIB}, None),
        (
            {"gid": GID, "state": "absent"},
            {(REALM_FS, GID): GIB},
            "delete_quotas_groups",
        ),
        (
            {"gname": GROUP, "state": "absent"},
            {(REALM_FS, GROUP): GIB},
            "delete_quotas_groups",
        ),
        ({"gid": GID, "state": "absent"}, {}, None),
    ]
    WRITES = ("post_quotas_groups", "patch_quotas_groups", "delete_quotas_groups")

    @staticmethod
    def _run(task, quotas, context, api_version="2.16", check_mode=False):
        blade = _blade(quotas)
        module = _module(check_mode=check_mode, context=context, **task)
        _run(module, blade, api_version=api_version)
        return module, blade

    def _written(self, blade):
        return [
            request
            for request in blade.mock_calls
            if request[0].startswith(self.WRITES)
        ]

    def test_module_runs_with_the_check_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        assert (
            sys.modules[MOD].fail_if_context_without_fleet
            is real_common.fail_if_context_without_fleet
        )

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("api_version", ["2.15", "2.16"])
    @pytest.mark.parametrize("context", ["array2", "array1,array2", "fleet1", " "])
    @pytest.mark.parametrize("task,quotas,write", TASKS)
    def test_context_that_names_another_array_fails_before_any_request(
        self, task, quotas, write, context, api_version, check_mode
    ):
        module, blade = self._run(task, quotas, context, api_version, check_mode)
        assert _failure(module) == self.NO_FLEET.format(context, api_version)
        # neither the file system nor a quota was read: only the name of the array
        assert blade.mock_calls == [call.get_arrays()]
        assert blade.quotas == quotas

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("api_version", ["2.15", "2.16"])
    @pytest.mark.parametrize("context", [LOCAL_ARRAY, "ARRAY1", " array1 "])
    @pytest.mark.parametrize("task,quotas,write", TASKS)
    def test_context_that_names_the_array_itself_is_carried_out_on_it(
        self, task, quotas, write, context, api_version, check_mode
    ):
        """What the same task sends without a context, after one read of
        the name of the array."""
        module, blade = self._run(task, quotas, context, api_version, check_mode)
        plain, twin = self._run(task, quotas, "", api_version, check_mode)
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args == plain.exit_json.call_args
        assert _changed(module) is bool(write)
        assert blade.mock_calls == [call.get_arrays()] + twin.mock_calls
        assert twin.get_arrays.call_count == 0
        assert [request[0] for request in self._written(blade)] == (
            [write] if write and not check_mode else []
        )
        for request in blade.mock_calls:
            assert "context_names" not in request[2]
        assert blade.quotas == twin.quotas

    @pytest.mark.parametrize("api_version", ["2.15", "2.16", "2.17", "2.30"])
    @pytest.mark.parametrize("task,quotas,write", TASKS)
    def test_task_without_a_context_does_not_read_the_name_of_the_array(
        self, task, quotas, write, api_version
    ):
        module, blade = self._run(task, quotas, "", api_version)
        assert _changed(module) is bool(write)
        assert blade.get_arrays.call_count == 0
        for request in blade.mock_calls:
            assert "context_names" not in request[2]

    @pytest.mark.parametrize("api_version", ["2.17", "2.24", "2.30"])
    @pytest.mark.parametrize("task,quotas,write", TASKS)
    def test_array_with_fleets_is_left_to_answer_for_the_context(
        self, task, quotas, write, api_version
    ):
        """Unchanged: from REST 2.17 the requests carry the context and the
        name of the array is not read for it."""
        module, blade = self._run(task, quotas, "array2", api_version)
        assert _changed(module) is bool(write)
        assert blade.get_arrays.call_count == 0
        sent = blade.get_quotas_groups.call_args_list + self._written(blade)
        assert len(sent) == (2 if write else 1)
        for request in sent:
            assert request[-1]["context_names"] == ["array2"]

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("answer", ["refused", "empty", "no name"])
    @pytest.mark.parametrize("task,quotas,write", TASKS)
    def test_name_of_the_array_that_cannot_be_read_fails_the_task(
        self, task, quotas, write, answer, check_mode
    ):
        blade = _blade(quotas)
        unnamed = Mock()
        unnamed.name = None
        blade.get_arrays.return_value = {
            "refused": _error(REFUSED),
            "empty": _response(items=[]),
            "no name": _response(items=[unnamed]),
        }[answer]
        module = _module(check_mode=check_mode, context="array2", **task)
        _run(module, blade, api_version="2.16")
        assert _failure(module) == (
            "Failed to read the name of the array, which context array2 is "
            "compared with. Error: "
            + (REFUSED if answer == "refused" else "The array returned no name.")
        )
        assert blade.mock_calls == [call.get_arrays()]
        assert blade.quotas == quotas

    @pytest.mark.parametrize("name", ["projects*", "projects,other", ""])
    def test_removal_of_what_no_name_names_is_settled_before_the_context(self, name):
        """Unchanged: what the names of the task alone decide comes before
        the array is contacted."""
        blade = _blade()
        module = _module(name=name, gid=GID, state="absent", context="array2")
        _run(module, blade, api_version="2.16")
        _unchanged_with_one_warning(module)
        _not_contacted(blade)

    def test_context_option_says_what_an_array_without_fleets_does(self):
        context = yaml.safe_load(DOCUMENTATION)["options"]["context"]
        text = " ".join(context["description"])
        assert "REST API below 2.17" in text
        assert "unless the context is the name of that array itself" in text
