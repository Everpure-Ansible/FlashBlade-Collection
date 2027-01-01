# Copyright: (c) 2026, Everpure Ansible Team <pure-ansible-team@everpuredata.com>
# GNU General Public License v3.0+ (see COPYING.GPLv3 or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Unit tests for purefb_userquota module."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import re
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
from plugins.modules.purefb_userquota import (
    DOCUMENTATION,
    EXAMPLES,
    get_quota,
    main,
)

MOD = "plugins.modules.purefb_userquota"
FQCN = "everpure.flashblade.purefb_userquota"
GIB = 1024**3
FS = "foo"
REALM_FS = "tenant1::foo"
OTHER_REALM_FS = "tenant2::foo"
ARRAY = "array1"
REFUSED = "refused"
# Messages of the array, as Purity//FB 4.8.8 sends them
NO_FS = "File system does not exist."
NO_MATCH = "File system was not found."
MANY_FS = "Cannot process more than one File system at a time."
NOT_PERMITTED = "Operation not permitted."
NO_NAMES = (
    "Cannot manage quotas using user names without either the NFS directory "
    "service enabled or an Active Directory configuration created with service "
    "principal names for the NFS service."
)
ZERO_QUOTA = "Quota must be greater than zero."
SYNTAX = "Syntax error in query."
NO_QUOTA = "Quota does not exist."


def _base_params(**overrides):
    params = {
        "name": FS,
        "uid": None,
        "uname": None,
        "state": "present",
        "quota": None,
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


def _named(name):
    item = Mock()
    item.name = name
    return item


def _response(items=None):
    """A 200 answer of the SDK."""
    res = Mock(spec=["status_code", "items", "total_item_count"])
    res.status_code = 200
    res.items = items if items is not None else []
    res.total_item_count = len(res.items)
    return res


def _error(message, status_code=400):
    """An error answer of the SDK: it has no items and no item count."""
    res = Mock(spec=["status_code", "errors"])
    res.status_code = status_code
    err = Mock()
    err.message = message
    res.errors = [err]
    return res


def _quota(file_system, user, quota):
    """A user quota as the array returns it, named <file system>/<uid>."""
    item = Mock()
    item.name = "{0}/{1}".format(file_system, user)
    item.file_system.name = file_system
    item.quota = quota
    item.usage = 0
    item.user.id = user if isinstance(user, int) else None
    item.user.name = None if isinstance(user, int) else user
    return item


def _filter_users(text):
    """The users a filter of the module selects: a uid or user names.

    The array takes a name in single or in double quotes and ends it at the
    next quote of that kind; terms can be joined with or. None for a filter
    it cannot read, as when the quote that encloses a name is inside it as
    well and what follows is no further term.
    """
    key, _sep, value = text.partition("=")
    if key == "user.id":
        return [int(value)]
    assert key == "user.name" and len(value) > 1 and value[0] in "'\""
    if not re.match("^{0}( or {0})*$".format(_USER_TERM), text):
        return None
    return [single or double for single, double in re.findall(_USER_TERM, text)]


_USER_TERM = r"""user\.name=(?:'([^']*)'|"([^"]*)")"""
# ("name1","name2"): a value the array reads as a list of values
_VALUE_LIST = re.compile(r'^\(\s*"[^"]*"(\s*,\s*"[^"]*")*\s*\)$')
INVALID_VALUE = "{0} is an invalid value for the specified attribute."


def _write_user(kwargs):
    """The user a POST, PATCH or DELETE of the module addresses."""
    assert ("uids" in kwargs) != ("user_names" in kwargs)
    return kwargs["uids"][0] if "uids" in kwargs else kwargs["user_names"][0]


def _blade(file_systems=(FS,), quotas=None, fleet=None, hidden=()):
    """A small stateful stand-in for the array.

    file_systems are the names the array knows; any other name answers 400.
    hidden are file systems outside the realm of a realm-scoped administrator:
    GET /file-systems answers 200 with no item for them and their quotas
    answer 400. quotas maps (file system, user) to a limit in bytes, where
    user is the uid or the user name of the task. POST, PATCH and DELETE
    change that state so that a later GET reads it back.

    The SDK sends a name as it is given. GET /file-systems reads a comma as
    a list of names and a * as a pattern and answers with every match; the
    quota endpoints take one file system, so they refuse a list and know no
    file system by the name of a pattern. The empty name a leading or a
    trailing comma leaves is ignored by both reads. A read finds a name
    whatever its letter case and whatever white space is around it; a write
    takes the file system by the name the array has for it.

    A read of quotas without a filter lists every quota of the file system.
    A filter on the user name reads * as a pattern and compares without
    regard to letter case. It takes the name in single or in double quotes;
    a quote of the enclosing kind inside the name is a syntax error. A
    backslash is a character like any other.

    fleet "member" puts the array in a fleet, REFUSED makes the fleet read
    fail the way it does for a realm-scoped administrator. blade.fail maps
    "get", "post", "patch" or "delete" to the message of a refused quota
    request. A quota of 0 is refused. blade.logins counts the logins.
    """
    blade = Mock()
    blade.quotas = dict(quotas or {})
    blade.fail = {}
    blade.logins = 0

    def _visible(name):
        return name in file_systems and name not in hidden

    def _selected(name, part):
        part = part.strip()
        if "*" in part:
            return fnmatchcase(name.lower(), part.lower())
        return name.lower() == part.lower()

    def _stored(name):
        """The visible file system a quota read addresses by one name."""
        for known in file_systems:
            if known not in hidden and known.lower() == name.strip().lower():
                return known
        return None

    def _users(name, user):
        """The users of the quotas of a file system that a filter selects."""
        users = [who for (fsys, who) in blade.quotas if fsys == name]
        if isinstance(user, int):
            return [who for who in users if who == user]
        named = [who for who in users if isinstance(who, str)]
        if _VALUE_LIST.match(user):
            listed = [entry.lower() for entry in re.findall(r'"([^"]*)"', user)]
            return [who for who in named if who.lower() in listed]
        if "*" in user:
            return [who for who in named if fnmatchcase(who.lower(), user.lower())]
        return [who for who in named if who.lower() == user.lower()]

    def _get_file_systems(**kwargs):
        name = kwargs["names"][0]
        parts = name.split(",")
        found = [
            known
            for known in file_systems
            if any(_selected(known, part) for part in parts)
        ]
        if not found:
            return _error(NO_MATCH if "*" in name else NO_FS)
        return _response([_named(known) for known in found if known not in hidden])

    def _get(**kwargs):
        name = kwargs["file_system_names"][0]
        if "get" in blade.fail:
            return _error(blade.fail["get"])
        names = [part for part in name.split(",") if part.strip()]
        if len(names) > 1:
            return _error(MANY_FS)
        name = _stored(names[0]) if names else None
        if name is None:
            return _error(NO_FS)
        if "filter" not in kwargs:
            users = [who for (fsys, who) in blade.quotas if fsys == name]
        else:
            wanted = _filter_users(kwargs["filter"])
            if wanted is None:
                return _error(SYNTAX)
            users = []
            for user in wanted:
                if (
                    isinstance(user, str)
                    and user.startswith("(")
                    and user.endswith(")")
                    and not _VALUE_LIST.match(user)
                ):
                    return _error(INVALID_VALUE.format(user))
                users.extend(who for who in _users(name, user) if who not in users)
        return _response(
            [_quota(name, who, blade.quotas[(name, who)]) for who in users]
        )

    def _post(**kwargs):
        name = kwargs["file_system_names"][0]
        if "post" in blade.fail or not _visible(name):
            return _error(blade.fail.get("post", NO_FS))
        if kwargs["quota"]["quota"] == 0:
            return _error(ZERO_QUOTA)
        blade.quotas[(name, _write_user(kwargs))] = kwargs["quota"]["quota"]
        return _response()

    def _patch(**kwargs):
        name = kwargs["file_system_names"][0]
        if "patch" in blade.fail or not _visible(name):
            return _error(blade.fail.get("patch", NO_FS))
        if kwargs["quota"]["quota"] == 0:
            return _error(ZERO_QUOTA)
        blade.quotas[(name, _write_user(kwargs))] = kwargs["quota"]["quota"]
        return _response()

    def _delete(**kwargs):
        name = kwargs["file_system_names"][0]
        if "delete" in blade.fail or not _visible(name):
            return _error(blade.fail.get("delete", NO_FS))
        users = _users(name, _write_user(kwargs))
        if not users:
            return _error(NO_QUOTA)
        del blade.quotas[(name, users[0])]
        return _response()

    blade.get_file_systems = Mock(side_effect=_get_file_systems)
    blade.get_quotas_users = Mock(side_effect=_get)
    blade.post_quotas_users = Mock(side_effect=_post)
    blade.patch_quotas_users = Mock(side_effect=_patch)
    blade.delete_quotas_users = Mock(side_effect=_delete)
    if fleet == REFUSED:
        blade.get_fleets = Mock(return_value=_error(NOT_PERMITTED))
    else:
        blade.get_fleets = Mock(
            return_value=_response([_named("fleet1")] if fleet else [])
        )
    blade.get_arrays = Mock(return_value=_response([_named(ARRAY)]))
    return blade


def _get_filesystem(module, blade):
    """What module_utils.common.get_filesystem does: one read by the task's name."""
    res = blade.get_file_systems(names=[module.params["name"]])
    if res.status_code == 200:
        items = list(res.items)
        if items:
            return items[0]
    return None


def _get_error_message(res):
    return res.errors[0].message


def _login(blade):
    """What get_system returns; the stand-in counts the logins."""
    blade.logins += 1
    return blade


def _run(module, blade, api_version="2.30", has_sdk=True):
    """Run main() against the stand-in; returns the patched AnsibleModule."""
    patchers = [
        patch(MOD + ".AnsibleModule", return_value=module),
        patch(MOD + ".get_system", side_effect=lambda _module: _login(blade)),
        patch(MOD + ".get_rest_api_version", return_value=api_version),
        patch(MOD + ".get_filesystem", side_effect=_get_filesystem),
        patch(MOD + ".get_error_message", side_effect=_get_error_message),
        patch(MOD + ".purefb_argument_spec", return_value={}),
        patch(MOD + ".LooseVersion", RealLooseVersion),
        patch(MOD + ".HAS_PYPURECLIENT", has_sdk),
        patch(MOD + ".UserQuotaPost", side_effect=lambda **kw: kw),
        patch(MOD + ".UserQuotaPatch", side_effect=lambda **kw: kw),
    ]
    started = [patcher.start() for patcher in patchers]
    try:
        main()
    except SystemExit:
        pass
    finally:
        for patcher in patchers:
            patcher.stop()
    return started[0]


def _lookup(module, blade, api_version="2.30"):
    """Call get_quota() the way main() does."""
    with patch(MOD + ".LooseVersion", RealLooseVersion), patch(
        MOD + ".get_rest_api_version", return_value=api_version
    ), patch(MOD + ".get_error_message", side_effect=_get_error_message):
        return get_quota(module, blade)


def _changed(module):
    module.fail_json.assert_not_called()
    module.exit_json.assert_called_once()
    return module.exit_json.call_args[1]["changed"]


def _failure(module):
    """The message of the one and only fail_json; nothing may exit after it."""
    module.fail_json.assert_called_once()
    module.exit_json.assert_not_called()
    return module.fail_json.call_args[1]["msg"]


def _kwargs(mocked):
    """The keyword arguments of the only call a blade method received."""
    mocked.assert_called_once()
    return mocked.call_args[1]


def _no_writes(blade):
    blade.post_quotas_users.assert_not_called()
    blade.patch_quotas_users.assert_not_called()
    blade.delete_quotas_users.assert_not_called()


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
    blade.get_quotas_users.assert_not_called()
    _no_writes(blade)


class TestGetQuota:
    """The read of one quota of one file system"""

    def test_uid_is_looked_up_by_user_id(self):
        blade = _blade(quotas={(FS, 1234): GIB})
        found = _lookup(_module(uid=1234), blade)
        assert found.quota == GIB
        assert found.name == "foo/1234"
        assert _kwargs(blade.get_quotas_users) == {
            "file_system_names": [FS],
            "filter": "user.id=1234",
        }

    def test_uid_zero_is_looked_up_by_user_id(self):
        blade = _blade(quotas={(FS, 0): GIB})
        found = _lookup(_module(uid=0), blade)
        assert found.user.id == 0
        assert _kwargs(blade.get_quotas_users)["filter"] == "user.id=0"

    def test_uname_is_looked_up_by_user_name(self):
        blade = _blade(quotas={(FS, "bar"): 2 * GIB})
        found = _lookup(_module(uname="bar"), blade)
        assert found.quota == 2 * GIB
        assert _kwargs(blade.get_quotas_users) == {
            "file_system_names": [FS],
            "filter": "user.name='bar'",
        }

    @pytest.mark.parametrize("user", [{"uid": 1234}, {"uname": "bar"}])
    def test_no_quota_is_none(self, user):
        blade = _blade(quotas={(FS, 99): GIB, (FS, "other"): GIB})
        assert _lookup(_module(**user), blade) is None

    @pytest.mark.parametrize("user", [{"uid": 1234}, {"uname": "bar"}])
    def test_context_is_sent_from_rest_2_17(self, user):
        blade = _blade()
        _lookup(_module(context="array2", **user), blade, api_version="2.17")
        assert _kwargs(blade.get_quotas_users)["context_names"] == ["array2"]

    @pytest.mark.parametrize("user", [{"uid": 1234}, {"uname": "bar"}])
    def test_context_is_not_sent_below_rest_2_17(self, user):
        blade = _blade()
        _lookup(_module(context="array2", **user), blade, api_version="2.16")
        assert "context_names" not in _kwargs(blade.get_quotas_users)

    @pytest.mark.parametrize("user", [{"uid": 1234}, {"uname": "bar"}])
    def test_no_context_is_not_sent(self, user):
        blade = _blade()
        _lookup(_module(**user), blade)
        assert "context_names" not in _kwargs(blade.get_quotas_users)

    def test_realm_name_is_sent_as_given(self):
        blade = _blade(
            file_systems=(FS, REALM_FS),
            quotas={(FS, 1234): 3 * GIB, (REALM_FS, 1234): GIB},
        )
        found = _lookup(_module(name=REALM_FS, uid=1234), blade)
        assert found.quota == GIB
        assert found.name == "tenant1::foo/1234"
        assert _kwargs(blade.get_quotas_users)["file_system_names"] == [REALM_FS]


class TestCreate:
    """state=present without a quota for the user"""

    def test_create_by_uid(self):
        blade = _blade()
        module = _module(uid=1234, quota="1G")
        _run(module, blade)
        assert _changed(module) is True
        assert _kwargs(blade.post_quotas_users) == {
            "file_system_names": [FS],
            "uids": [1234],
            "quota": {"quota": GIB},
        }
        assert blade.quotas == {(FS, 1234): GIB}

    def test_create_for_uid_zero(self):
        blade = _blade()
        module = _module(uid=0, quota="1G")
        _run(module, blade)
        assert _changed(module) is True
        assert _kwargs(blade.post_quotas_users)["uids"] == [0]
        assert "user_names" not in _kwargs(blade.post_quotas_users)

    def test_create_by_uname(self):
        blade = _blade()
        module = _module(uname="bar", quota="1G")
        _run(module, blade)
        assert _changed(module) is True
        assert _kwargs(blade.post_quotas_users) == {
            "file_system_names": [FS],
            "user_names": ["bar"],
            "quota": {"quota": GIB},
        }

    @pytest.mark.parametrize(
        "text, size",
        [
            ("1M", 1024**2),
            ("20G", 20 * 1024**3),
            ("1T", 1024**4),
            ("1P", 1024**5),
        ],
    )
    def test_quota_units(self, text, size):
        blade = _blade()
        module = _module(uid=1234, quota=text)
        _run(module, blade)
        assert _changed(module) is True
        assert blade.quotas == {(FS, 1234): size}

    @pytest.mark.parametrize("user", [{"uid": 1234}, {"uname": "bar"}])
    def test_create_twice_is_idempotent(self, user):
        blade = _blade()
        first = _module(quota="1G", **user)
        _run(first, blade)
        second = _module(quota="1G", **user)
        _run(second, blade)
        assert _changed(first) is True
        assert _changed(second) is False
        blade.post_quotas_users.assert_called_once()
        blade.patch_quotas_users.assert_not_called()

    @pytest.mark.parametrize("user", [{"uid": 1234}, {"uname": "bar"}])
    def test_create_check_mode_sends_nothing(self, user):
        blade = _blade()
        module = _module(check_mode=True, quota="1G", **user)
        _run(module, blade)
        assert _changed(module) is True
        _no_writes(blade)
        assert blade.quotas == {}

    def test_create_failure_by_uid_has_the_array_message(self):
        blade = _blade()
        blade.fail["post"] = NO_FS
        module = _module(uid=1234, quota="1G")
        _run(module, blade)
        msg = _failure(module)
        assert "UID 1234 on filesystem foo" in msg
        assert msg.endswith("Error: " + NO_FS)

    def test_create_failure_by_uname_has_the_array_message(self):
        blade = _blade()
        blade.fail["post"] = NO_NAMES
        module = _module(uname="bar", quota="1G")
        _run(module, blade)
        msg = _failure(module)
        assert "username bar on filesystem foo" in msg
        assert msg.endswith("Error: " + NO_NAMES)
        assert blade.quotas == {}


class TestUpdate:
    """state=present with a quota for the user"""

    def test_update_by_uid(self):
        blade = _blade(quotas={(FS, 1234): GIB})
        module = _module(uid=1234, quota="20G")
        _run(module, blade)
        assert _changed(module) is True
        assert _kwargs(blade.patch_quotas_users) == {
            "file_system_names": [FS],
            "uids": [1234],
            "quota": {"quota": 20 * GIB},
        }
        blade.post_quotas_users.assert_not_called()
        assert blade.quotas == {(FS, 1234): 20 * GIB}

    def test_update_by_uname(self):
        blade = _blade(quotas={(FS, "bar"): GIB})
        module = _module(uname="bar", quota="20G")
        _run(module, blade)
        assert _changed(module) is True
        assert _kwargs(blade.patch_quotas_users) == {
            "file_system_names": [FS],
            "user_names": ["bar"],
            "quota": {"quota": 20 * GIB},
        }

    @pytest.mark.parametrize("user", [1234, "bar"])
    def test_lower_quota_is_a_change(self, user):
        blade = _blade(quotas={(FS, user): 20 * GIB})
        key = "uid" if isinstance(user, int) else "uname"
        module = _module(quota="1G", **{key: user})
        _run(module, blade)
        assert _changed(module) is True
        blade.patch_quotas_users.assert_called_once()
        assert blade.quotas == {(FS, user): GIB}

    @pytest.mark.parametrize("user", [1234, 0, "bar"])
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_same_quota_is_unchanged(self, user, check_mode):
        blade = _blade(quotas={(FS, user): GIB})
        key = "uid" if isinstance(user, int) else "uname"
        module = _module(check_mode=check_mode, quota="1G", **{key: user})
        _run(module, blade)
        assert _changed(module) is False
        _no_writes(blade)

    @pytest.mark.parametrize("user", [1234, "bar"])
    def test_update_twice_is_idempotent(self, user):
        blade = _blade(quotas={(FS, user): GIB})
        key = "uid" if isinstance(user, int) else "uname"
        first = _module(quota="2G", **{key: user})
        _run(first, blade)
        second = _module(quota="2G", **{key: user})
        _run(second, blade)
        assert _changed(first) is True
        assert _changed(second) is False
        blade.patch_quotas_users.assert_called_once()

    @pytest.mark.parametrize("user", [1234, "bar"])
    def test_update_check_mode_sends_nothing(self, user):
        blade = _blade(quotas={(FS, user): GIB})
        key = "uid" if isinstance(user, int) else "uname"
        module = _module(check_mode=True, quota="2G", **{key: user})
        _run(module, blade)
        assert _changed(module) is True
        _no_writes(blade)
        assert blade.quotas == {(FS, user): GIB}

    def test_update_failure_by_uid_has_the_array_message(self):
        blade = _blade(quotas={(FS, 1234): GIB})
        blade.fail["patch"] = NO_FS
        module = _module(uid=1234, quota="2G")
        _run(module, blade)
        msg = _failure(module)
        assert "UID 1234 on filesystem foo" in msg
        assert msg.endswith("Error: " + NO_FS)
        assert blade.quotas == {(FS, 1234): GIB}

    def test_update_failure_by_uname_has_the_array_message(self):
        blade = _blade(quotas={(FS, "bar"): GIB})
        blade.fail["patch"] = NO_NAMES
        module = _module(uname="bar", quota="2G")
        _run(module, blade)
        msg = _failure(module)
        assert "bar on filesystem foo" in msg
        assert msg.endswith("Error: " + NO_NAMES)


class TestDelete:
    """state=absent"""

    def test_delete_by_uid(self):
        blade = _blade(quotas={(FS, 1234): GIB, (FS, 99): GIB})
        module = _module(uid=1234, state="absent")
        _run(module, blade)
        assert _changed(module) is True
        assert _kwargs(blade.delete_quotas_users) == {
            "file_system_names": [FS],
            "uids": [1234],
        }
        assert blade.quotas == {(FS, 99): GIB}

    def test_delete_for_uid_zero(self):
        blade = _blade(quotas={(FS, 0): GIB})
        module = _module(uid=0, state="absent")
        _run(module, blade)
        assert _changed(module) is True
        assert _kwargs(blade.delete_quotas_users)["uids"] == [0]

    def test_delete_by_uname(self):
        blade = _blade(quotas={(FS, "bar"): GIB})
        module = _module(uname="bar", state="absent")
        _run(module, blade)
        assert _changed(module) is True
        assert _kwargs(blade.delete_quotas_users) == {
            "file_system_names": [FS],
            "user_names": ["bar"],
        }
        assert blade.quotas == {}

    @pytest.mark.parametrize("user", [{"uid": 1234}, {"uname": "bar"}])
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_delete_without_quota_is_unchanged(self, user, check_mode):
        blade = _blade(quotas={(FS, 99): GIB})
        module = _module(check_mode=check_mode, state="absent", **user)
        _run(module, blade)
        assert _changed(module) is False
        _no_writes(blade)

    @pytest.mark.parametrize("user", [1234, "bar"])
    def test_delete_twice_is_idempotent(self, user):
        blade = _blade(quotas={(FS, user): GIB})
        key = "uid" if isinstance(user, int) else "uname"
        first = _module(state="absent", **{key: user})
        _run(first, blade)
        second = _module(state="absent", **{key: user})
        _run(second, blade)
        assert _changed(first) is True
        assert _changed(second) is False
        blade.delete_quotas_users.assert_called_once()

    @pytest.mark.parametrize("user", [1234, "bar"])
    def test_delete_check_mode_sends_nothing(self, user):
        blade = _blade(quotas={(FS, user): GIB})
        key = "uid" if isinstance(user, int) else "uname"
        module = _module(check_mode=True, state="absent", **{key: user})
        _run(module, blade)
        assert _changed(module) is True
        _no_writes(blade)
        assert blade.quotas == {(FS, user): GIB}

    def test_delete_failure_by_uid_has_the_array_message(self):
        blade = _blade(quotas={(FS, 1234): GIB})
        blade.fail["delete"] = NO_FS
        module = _module(uid=1234, state="absent")
        _run(module, blade)
        msg = _failure(module)
        assert "UID 1234 on filesystem foo" in msg
        assert msg.endswith("Error: " + NO_FS)
        assert blade.quotas == {(FS, 1234): GIB}

    def test_delete_failure_by_uname_has_the_array_message(self):
        blade = _blade(quotas={(FS, "bar"): GIB})
        blade.fail["delete"] = NO_NAMES
        module = _module(uname="bar", state="absent")
        _run(module, blade)
        msg = _failure(module)
        assert "username bar on filesystem foo" in msg
        assert msg.endswith("Error: " + NO_NAMES)


class TestRefusedQuotaRead:
    """Only an answered read says that the user has no quota"""

    @pytest.mark.parametrize("state", ["present", "absent"])
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_refused_read_by_uid_has_the_array_message(self, state, check_mode):
        blade = _blade(quotas={(FS, 1234): GIB})
        blade.fail["get"] = NOT_PERMITTED
        module = _module(check_mode=check_mode, uid=1234, quota="2G", state=state)
        _run(module, blade)
        msg = _failure(module)
        assert "UID 1234 on filesystem foo" in msg
        assert msg.endswith("Error: " + NOT_PERMITTED)
        _no_writes(blade)
        assert blade.quotas == {(FS, 1234): GIB}

    @pytest.mark.parametrize("state", ["present", "absent"])
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_refused_read_by_uname_has_the_array_message(self, state, check_mode):
        blade = _blade(quotas={(FS, "bar"): GIB})
        blade.fail["get"] = NOT_PERMITTED
        module = _module(check_mode=check_mode, uname="bar", quota="2G", state=state)
        _run(module, blade)
        msg = _failure(module)
        assert "username bar on filesystem foo" in msg
        assert msg.endswith("Error: " + NOT_PERMITTED)
        _no_writes(blade)
        assert blade.quotas == {(FS, "bar"): GIB}

    @pytest.mark.parametrize("user", [{"uid": 1234}, {"uname": "bar"}])
    def test_get_quota_fails_on_a_refused_read(self, user):
        blade = _blade()
        blade.fail["get"] = NOT_PERMITTED
        module = _module(**user)
        with pytest.raises(SystemExit):
            _lookup(module, blade)
        assert _failure(module).endswith("Error: " + NOT_PERMITTED)

    @pytest.mark.parametrize(
        "name, message", [(FS + "," + REALM_FS, MANY_FS), ("fo*", NO_FS)]
    )
    def test_quota_read_takes_one_file_system(self, name, message):
        """The answer of the array to a list or a pattern, were one sent."""
        quotas = {(FS, 1234): 3 * GIB, (REALM_FS, 1234): GIB}
        blade = _blade(file_systems=(FS, REALM_FS), quotas=quotas)
        module = _module(name=name, uid=1234)
        with pytest.raises(SystemExit):
            _lookup(module, blade)
        assert _failure(module).endswith("Error: " + message)

    def test_quota_read_ignores_a_trailing_comma(self):
        blade = _blade(quotas={(FS, 1234): GIB})
        assert _lookup(_module(name=FS + ",", uid=1234), blade).quota == GIB


class TestRefusedWrite:
    """A refused write names what was asked, the user and the array's reason"""

    # request, user of the task, the word for the request, the user as reported
    CASES = [
        ("post", {"uid": 1234}, "create", "UID 1234"),
        ("post", {"uid": 0}, "create", "UID 0"),
        ("post", {"uname": "bar"}, "create", "username bar"),
        ("patch", {"uid": 1234}, "update", "UID 1234"),
        ("patch", {"uid": 0}, "update", "UID 0"),
        ("patch", {"uname": "bar"}, "update", "username bar"),
        ("delete", {"uid": 1234}, "delete", "UID 1234"),
        ("delete", {"uid": 0}, "delete", "UID 0"),
        ("delete", {"uname": "bar"}, "delete", "username bar"),
    ]

    @staticmethod
    def _refused(verb, user, name=FS, context=""):
        """Run the task whose only write is verb, refused with NOT_PERMITTED."""
        key = list(user.values())[0]
        quotas = {} if verb == "post" else {(name, key): GIB}
        blade = _blade(file_systems=(FS, REALM_FS), quotas=quotas)
        blade.fail[verb] = NOT_PERMITTED
        module = _module(
            name=name,
            state="absent" if verb == "delete" else "present",
            quota=None if verb == "delete" else "2G",
            context=context,
            **user
        )
        _run(module, blade)
        getattr(blade, verb + "_quotas_users").assert_called_once()
        assert blade.quotas == quotas
        return _failure(module)

    @pytest.mark.parametrize("verb, user, action, reported", CASES)
    @pytest.mark.parametrize("name", [FS, REALM_FS])
    @pytest.mark.parametrize("context", ["", "array2"])
    def test_whole_message(self, verb, user, action, reported, name, context):
        msg = self._refused(verb, user, name=name, context=context)
        assert (
            msg
            == "Failed to {0} quota for {1} on filesystem {2}. Error: {3}".format(
                action, reported, name, NOT_PERMITTED
            )
        )

    @pytest.mark.parametrize("verb", ["post", "patch", "delete"])
    def test_user_name_is_not_called_a_uid(self, verb):
        msg = self._refused(verb, {"uname": "bar"})
        assert "username bar" in msg
        assert "UID" not in msg

    @pytest.mark.parametrize("verb", ["post", "patch", "delete"])
    def test_uid_is_not_called_a_user_name(self, verb):
        msg = self._refused(verb, {"uid": 1234})
        assert "UID 1234" in msg
        assert "username" not in msg


class TestZeroQuota:
    """A quota of 0, which the array does not take, is refused by the module"""

    # Every one of these is 0 bytes; the last is rounded down to it.
    ZERO = ["0", "0M", "0G", "0T", "0.0000001M"]
    USERS = [{"uid": 1234}, {"uid": 0}, {"uname": "bar"}]

    @staticmethod
    def _message(quota):
        return "quota {0} is not allowed: a quota must be greater than zero.".format(
            quota
        )

    @pytest.mark.parametrize("quota", ZERO)
    @pytest.mark.parametrize("user", USERS)
    @pytest.mark.parametrize("has_quota", [False, True])
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_refused_before_the_array_is_contacted(
        self, quota, user, has_quota, check_mode
    ):
        """The same failure for a create and an update, in check mode as well."""
        key = list(user.values())[0]
        quotas = {(FS, key): GIB} if has_quota else {}
        blade = _blade(quotas=quotas)
        module = _module(check_mode=check_mode, quota=quota, **user)
        _run(module, blade)
        assert _failure(module) == self._message(quota)
        _not_contacted(blade)
        assert blade.quotas == quotas

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_refused_before_the_file_system_is_looked_up(self, check_mode):
        blade = _blade(file_systems=())
        module = _module(check_mode=check_mode, uid=1234, quota="0M")
        _run(module, blade)
        assert _failure(module) == self._message("0M")
        _not_contacted(blade)

    def test_name_is_checked_first(self):
        blade = _blade()
        module = _module(name="fo*", uid=1234, quota="0M")
        _run(module, blade)
        assert "is not the name of one filesystem" in _failure(module)
        _not_contacted(blade)

    @pytest.mark.parametrize("user", USERS)
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_absent_reads_no_quota(self, user, check_mode):
        """state absent takes no quota, so a 0 given with it is not looked at."""
        key = list(user.values())[0]
        blade = _blade(quotas={(FS, key): GIB})
        module = _module(check_mode=check_mode, state="absent", quota="0", **user)
        _run(module, blade)
        assert _changed(module) is True
        if check_mode:
            _no_writes(blade)
            assert blade.quotas == {(FS, key): GIB}
        else:
            blade.delete_quotas_users.assert_called_once()
            assert blade.quotas == {}

    def test_absent_without_a_quota_on_the_array(self):
        blade = _blade()
        module = _module(uid=1234, state="absent", quota="0")
        _run(module, blade)
        assert _changed(module) is False
        _no_writes(blade)

    @pytest.mark.parametrize("quota, size", [("1", 1), ("0.5M", 512 * 1024)])
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_small_quota_is_taken(self, quota, size, check_mode):
        """Anything above 0 bytes is sent as before."""
        blade = _blade()
        module = _module(check_mode=check_mode, uid=1234, quota=quota)
        _run(module, blade)
        assert _changed(module) is True
        if check_mode:
            _no_writes(blade)
        else:
            assert _kwargs(blade.post_quotas_users)["quota"] == {"quota": size}


class TestQuotaIsASize:
    """A quota that is no size is refused by the module, with state present"""

    NO_SIZE = ["-1G", "-0", "abc", "", "10Gb", "5 apples"]
    USERS = [{"uid": 1234}, {"uid": 0}, {"uname": "bar"}]

    @staticmethod
    def _message(quota):
        return (
            "quota {0} is not allowed: it is not a size. A quota is a number of "
            "bytes greater than zero, or such a number with a unit: K, M, G, T "
            "or P.".format(quota)
        )

    @pytest.mark.parametrize("quota", NO_SIZE)
    @pytest.mark.parametrize("user", USERS)
    @pytest.mark.parametrize("has_quota", [False, True])
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_refused_before_the_array_is_contacted(
        self, quota, user, has_quota, check_mode
    ):
        """The same failure for a create and an update, in check mode as well."""
        key = list(user.values())[0]
        quotas = {(FS, key): GIB} if has_quota else {}
        blade = _blade(quotas=quotas)
        module = _module(check_mode=check_mode, quota=quota, **user)
        _run(module, blade)
        assert _failure(module) == self._message(quota)
        _not_contacted(blade)
        assert blade.quotas == quotas

    @pytest.mark.parametrize("quota", NO_SIZE)
    @pytest.mark.parametrize("user", USERS)
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_absent_does_not_look_at_the_quota(self, quota, user, check_mode):
        key = list(user.values())[0]
        blade = _blade(quotas={(FS, key): GIB})
        module = _module(check_mode=check_mode, state="absent", quota=quota, **user)
        _run(module, blade)
        assert _changed(module) is True
        assert blade.quotas == ({(FS, key): GIB} if check_mode else {})

    @pytest.mark.parametrize("quota", NO_SIZE)
    def test_absent_without_a_quota_on_the_array(self, quota):
        blade = _blade()
        module = _module(uid=1234, state="absent", quota=quota)
        _run(module, blade)
        assert _changed(module) is False
        _no_writes(blade)

    @pytest.mark.parametrize(
        "quota, size", [("1.5G", 3 * GIB // 2), ("1K", 1024), ("7", 7)]
    )
    def test_a_size_is_taken(self, quota, size):
        blade = _blade()
        module = _module(uid=1234, quota=quota)
        _run(module, blade)
        assert _changed(module) is True
        assert _kwargs(blade.post_quotas_users)["quota"] == {"quota": size}


class TestNameIsOneFileSystem:
    """A name the array reads as a list or as a pattern is refused, unless
    the task only removes a quota: then there is nothing to remove"""

    FILE_SYSTEMS = (FS, REALM_FS, OTHER_REALM_FS)
    NAMES = [
        FS + "," + REALM_FS,
        REALM_FS + "," + OTHER_REALM_FS,
        FS + ",",
        "," + REALM_FS,
        "fo*",
        "zz*",
        "tenant1::fo*",
        "tenant*::foo",
        "*",
    ]

    @pytest.mark.parametrize("name", NAMES)
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_refused_before_the_array_is_contacted(self, name, check_mode):
        quotas = {(fsys, 1234): GIB for fsys in self.FILE_SYSTEMS}
        blade = _blade(file_systems=self.FILE_SYSTEMS, quotas=quotas)
        module = _module(check_mode=check_mode, name=name, uid=1234, quota="9G")
        _run(module, blade)
        assert _failure(module) == (
            "name {0} is not the name of one filesystem: the array reads a "
            "comma as a separator of names and * as a pattern.".format(name)
        )
        module.warn.assert_not_called()
        _not_contacted(blade)
        assert blade.quotas == quotas

    @pytest.mark.parametrize("name", [FS + "," + REALM_FS, FS + ",", "fo*"])
    def test_refused_for_a_user_name(self, name):
        quotas = {(fsys, "bar"): GIB for fsys in self.FILE_SYSTEMS}
        blade = _blade(file_systems=self.FILE_SYSTEMS, quotas=quotas)
        module = _module(name=name, uname="bar", quota="9G")
        _run(module, blade)
        assert "is not the name of one filesystem" in _failure(module)
        _not_contacted(blade)
        assert blade.quotas == quotas

    @pytest.mark.parametrize("name", [FS + "," + REALM_FS, "tenant1::fo*"])
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_refused_for_a_realm_administrator(self, name, check_mode):
        quotas = {(FS, 1234): 3 * GIB, (REALM_FS, 1234): GIB}
        blade = _blade(
            file_systems=(FS, REALM_FS),
            quotas=quotas,
            fleet=REFUSED,
            hidden=(FS,),
        )
        module = _module(check_mode=check_mode, name=name, uid=1234, quota="9G")
        _run(module, blade)
        assert "is not the name of one filesystem" in _failure(module)
        _not_contacted(blade)
        assert blade.quotas == quotas

    @pytest.mark.parametrize("name", NAMES + ["", "   ", "fo*,", "foo\nbar"])
    @pytest.mark.parametrize("user", [{"uid": 1234}, {"uname": "bar"}])
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_absent_has_nothing_to_remove(self, name, user, check_mode):
        """No file system has such a name, so it has no quota to delete."""
        key = list(user.values())[0]
        quotas = {(fsys, key): GIB for fsys in self.FILE_SYSTEMS}
        blade = _blade(file_systems=self.FILE_SYSTEMS, quotas=quotas)
        module = _module(
            check_mode=check_mode, name=name, quota="9G", state="absent", **user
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
            ("fo*", "name 'fo*'"),
            ("tenant1::fo*", "name 'fo*'"),
            ("tenant*::foo", "realm of name 'tenant*'"),
            ("tenant1::", "name ''"),
            ("::foo", "realm of name ''"),
            ("tenant1,tenant2::foo", "realm of name 'tenant1,tenant2'"),
        ],
    )
    def test_absent_names_the_part_that_is_no_name(self, name, shown):
        """A name in a realm has two parts and each is the name of one object."""
        quotas = {(fsys, 1234): GIB for fsys in self.FILE_SYSTEMS}
        blade = _blade(file_systems=self.FILE_SYSTEMS, quotas=quotas)
        module = _module(name=name, uid=1234, state="absent")
        _run(module, blade)
        assert _unchanged_with_one_warning(module).startswith(shown + " is not")
        _not_contacted(blade)
        assert blade.quotas == quotas

    @pytest.mark.parametrize("fsys", FILE_SYSTEMS)
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_absent_takes_one_name(self, fsys, check_mode):
        """The realm separator is no list: the quota of that file system goes."""
        quotas = {(known, 1234): GIB for known in self.FILE_SYSTEMS}
        blade = _blade(file_systems=self.FILE_SYSTEMS, quotas=dict(quotas))
        module = _module(check_mode=check_mode, name=fsys, uid=1234, state="absent")
        _run(module, blade)
        assert _changed(module) is True
        module.warn.assert_not_called()
        if not check_mode:
            del quotas[(fsys, 1234)]
        assert blade.quotas == quotas

    @pytest.mark.parametrize("fsys", FILE_SYSTEMS)
    def test_one_name_is_taken(self, fsys):
        """The realm separator is no list: a single name passes."""
        blade = _blade(file_systems=self.FILE_SYSTEMS, quotas={(fsys, 1234): GIB})
        module = _module(name=fsys, uid=1234, quota="1G")
        _run(module, blade)
        assert _changed(module) is False
        assert blade.logins == 1
        blade.get_file_systems.assert_called_once_with(names=[fsys])
        _no_writes(blade)


class TestAbsentUser:
    """state absent deletes the quota of the one user the task names"""

    QUOTAS = {(FS, "bar"): GIB, (FS, "baz"): 2 * GIB, (FS, 1234): 3 * GIB}

    def test_module_runs_with_the_name_helpers_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        for helper in (
            "absent_unless_one_object_name",
            "one_object_name",
            "same_object_name",
        ):
            assert getattr(sys.modules[MOD], helper) is getattr(real_common, helper)

    @pytest.mark.parametrize(
        "uname", ["bar,baz", "bar,", ",bar", "ba*", "bar*", "*", "", "  ", "bar\nbaz"]
    )
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_name_of_no_user_ends_the_removal_unchanged(self, uname, check_mode):
        """Also a pattern that matches one user: the task does not name it."""
        blade = _blade(quotas=self.QUOTAS)
        module = _module(check_mode=check_mode, uname=uname, state="absent")
        _run(module, blade)
        warning = _unchanged_with_one_warning(module)
        assert warning.startswith("uname {0!r} is not the name of one".format(uname))
        _not_contacted(blade)
        assert blade.quotas == self.QUOTAS

    @pytest.mark.parametrize("uname", ["bar,baz", "bar,", "ba*", "*"])
    def test_only_a_removing_task_is_settled_by_the_user_name(self, uname):
        """state present reads such a name as before."""
        blade = _blade(quotas=self.QUOTAS)
        module = _module(uname=uname, quota="1G")
        _run(module, blade)
        module.warn.assert_not_called()
        assert blade.logins == 1
        for request in blade.get_quotas_users.call_args_list:
            assert request[1]["filter"] == "user.name='{0}'".format(uname)

    @pytest.mark.parametrize("uname", ["nobody", "ba", "o'nobody"])
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_user_without_a_quota_is_unchanged(self, uname, check_mode):
        blade = _blade(quotas=self.QUOTAS)
        module = _module(check_mode=check_mode, uname=uname, state="absent")
        _run(module, blade)
        assert _changed(module) is False
        module.warn.assert_not_called()
        _no_writes(blade)
        assert blade.quotas == self.QUOTAS

    @pytest.mark.parametrize("uname", ["bar", " bar ", "bar  "])
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_white_space_around_the_user_name_is_ignored(self, uname, check_mode):
        blade = _blade(quotas=self.QUOTAS)
        module = _module(check_mode=check_mode, uname=uname, state="absent")
        _run(module, blade)
        assert _changed(module) is True
        assert _kwargs(blade.get_quotas_users)["filter"] == "user.name='bar'"
        if check_mode:
            _no_writes(blade)
        else:
            assert _kwargs(blade.delete_quotas_users) == {
                "file_system_names": [FS],
                "user_names": ["bar"],
            }
            assert blade.quotas == {(FS, "baz"): 2 * GIB, (FS, 1234): 3 * GIB}

    @pytest.mark.parametrize("name", ["FOO", " foo ", "  Foo"])
    @pytest.mark.parametrize("user", [{"uid": 1234}, {"uname": "bar"}])
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_quota_goes_under_the_name_the_array_has_for_the_file_system(
        self, name, user, check_mode
    ):
        key = list(user.values())[0]
        blade = _blade(quotas=self.QUOTAS)
        module = _module(check_mode=check_mode, name=name, state="absent", **user)
        _run(module, blade)
        assert _changed(module) is True
        module.warn.assert_not_called()
        blade.get_file_systems.assert_called_once_with(names=[name])
        assert _kwargs(blade.get_quotas_users)["file_system_names"] == [FS]
        if check_mode:
            _no_writes(blade)
            assert blade.quotas == self.QUOTAS
        else:
            assert _kwargs(blade.delete_quotas_users)["file_system_names"] == [FS]
            assert (FS, key) not in blade.quotas
            assert len(blade.quotas) == 2

    def test_file_system_named_in_another_form_keeps_the_name_of_the_task(self):
        """Only letter case and white space are taken from the array."""
        blade = _blade(file_systems=(REALM_FS,), quotas={(REALM_FS, 1234): GIB})
        blade.get_file_systems = Mock(return_value=_response([_named(FS)]))
        module = _module(name=REALM_FS, uid=1234, state="absent")
        _run(module, blade)
        assert _changed(module) is True
        assert _kwargs(blade.delete_quotas_users)["file_system_names"] == [REALM_FS]

    @pytest.mark.parametrize(
        "uname, name_filter",
        [
            # a single quote goes in double quotes
            ("o'brien", 'user.name="o\'brien"'),
            # a backslash and a double quote are characters like any other
            ("corp\\dole", "user.name='corp\\dole'"),
            ('d"ole', "user.name='d\"ole'"),
        ],
    )
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_user_name_with_a_quote_or_backslash_is_selected_with_a_filter(
        self, uname, name_filter, check_mode
    ):
        """The quotas of the file system are not listed for such a name."""
        quotas = dict(self.QUOTAS)
        quotas[(FS, uname)] = 4 * GIB
        blade = _blade(quotas=quotas)
        module = _module(check_mode=check_mode, uname=uname, state="absent")
        _run(module, blade)
        assert _changed(module) is True
        module.warn.assert_not_called()
        assert _kwargs(blade.get_quotas_users) == {
            "file_system_names": [FS],
            "filter": name_filter,
        }
        if check_mode:
            _no_writes(blade)
        else:
            assert _kwargs(blade.delete_quotas_users) == {
                "file_system_names": [FS],
                "user_names": [uname],
            }
            assert blade.quotas == self.QUOTAS

    @pytest.mark.parametrize(
        "api_version, sent", [("2.17", True), ("2.30", True), ("2.16", False)]
    )
    def test_user_name_with_a_quote_is_selected_with_the_context(
        self, api_version, sent
    ):
        blade = _blade(quotas={(FS, "o'brien"): GIB})
        # below REST 2.17 only the array itself can be named, and is not sent
        context = "array2" if sent else ARRAY
        module = _module(uname="o'brien", state="absent", context=context)
        _run(module, blade, api_version=api_version)
        assert _changed(module) is True
        expected = {"file_system_names": [FS], "filter": 'user.name="o\'brien"'}
        if sent:
            expected["context_names"] = ["array2"]
        assert _kwargs(blade.get_quotas_users) == expected

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_user_name_no_filter_can_hold_is_looked_for_in_the_quotas(self, check_mode):
        """A name with both kinds of quote: the array refuses either filter,
        so the quotas of the file system are read instead."""
        uname = "o'bri\"en"
        quotas = dict(self.QUOTAS)
        quotas[(FS, uname)] = 4 * GIB
        blade = _blade(quotas=quotas)
        module = _module(check_mode=check_mode, uname=uname, state="absent")
        _run(module, blade)
        assert _changed(module) is True
        assert _kwargs(blade.get_quotas_users) == {"file_system_names": [FS]}
        if check_mode:
            _no_writes(blade)
        else:
            assert _kwargs(blade.delete_quotas_users) == {
                "file_system_names": [FS],
                "user_names": [uname],
            }
            assert blade.quotas == self.QUOTAS

    @pytest.mark.parametrize(
        "api_version, sent", [("2.17", True), ("2.30", True), ("2.16", False)]
    )
    def test_quotas_are_listed_with_the_context(self, api_version, sent):
        uname = "o'bri\"en"
        blade = _blade(quotas={(FS, uname): GIB})
        # below REST 2.17 only the array itself can be named, and is not sent
        context = "array2" if sent else ARRAY
        module = _module(uname=uname, state="absent", context=context)
        _run(module, blade, api_version=api_version)
        assert _changed(module) is True
        expected = {"file_system_names": [FS]}
        if sent:
            expected["context_names"] = ["array2"]
        assert _kwargs(blade.get_quotas_users) == expected

    @pytest.mark.parametrize("uname", ["o'brien", "o'bri\"en"])
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_refused_read_fails_with_the_array_message(self, uname, check_mode):
        """Filtered or listed, a read the array refuses is no absence."""
        blade = _blade(quotas={(FS, uname): GIB})
        blade.fail["get"] = NOT_PERMITTED
        module = _module(check_mode=check_mode, uname=uname, state="absent")
        _run(module, blade)
        assert _failure(module) == (
            "Failed to read quota for username {0} on filesystem foo. "
            "Error: {1}".format(uname, NOT_PERMITTED)
        )
        _no_writes(blade)

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_state_present_selects_such_a_user_in_double_quotes_too(self, check_mode):
        blade = _blade(quotas={(FS, "o'brien"): GIB})
        module = _module(check_mode=check_mode, uname="o'brien", quota="2G")
        _run(module, blade)
        assert _changed(module) is True
        assert blade.get_quotas_users.call_args_list[0][1]["filter"] == (
            'user.name="o\'brien"'
        )
        if check_mode:
            _no_writes(blade)
        else:
            assert _kwargs(blade.patch_quotas_users) == {
                "file_system_names": [FS],
                "user_names": ["o'brien"],
                "quota": {"quota": 2 * GIB},
            }

    def test_quota_spelled_as_given_is_preferred_among_the_listed(self):
        """What the filter does for a name it can hold: any letter case."""
        blade = _blade(quotas={(FS, "O'BRI\"EN"): GIB, (FS, "o'bri\"en"): 2 * GIB})
        module = _module(check_mode=True, uname="o'bri\"en", state="absent")
        assert _lookup(module, blade).quota == 2 * GIB
        other = _module(check_mode=True, uname="O'Bri\"en", state="absent")
        assert _lookup(other, blade).quota == GIB

    def test_user_name_in_another_letter_case_is_sent_as_given(self):
        """The filter of the array compares names without regard to letter
        case. The delete names the user as the task does."""
        blade = _blade(quotas=self.QUOTAS)
        module = _module(uname="BAR", state="absent")
        _run(module, blade)
        assert _changed(module) is True
        assert _kwargs(blade.delete_quotas_users)["user_names"] == ["BAR"]


class TestRealm:
    """A file system in a realm is named realm::name"""

    def test_create_in_realm_leaves_the_array_level_namesake(self):
        blade = _blade(file_systems=(FS, REALM_FS), quotas={(FS, 1234): 3 * GIB})
        module = _module(name=REALM_FS, uid=1234, quota="1G")
        _run(module, blade)
        assert _changed(module) is True
        blade.get_file_systems.assert_called_once_with(names=[REALM_FS])
        assert _kwargs(blade.post_quotas_users) == {
            "file_system_names": [REALM_FS],
            "uids": [1234],
            "quota": {"quota": GIB},
        }
        assert blade.quotas == {(FS, 1234): 3 * GIB, (REALM_FS, 1234): GIB}

    def test_realm_quota_is_compared_with_the_realm_file_system(self):
        blade = _blade(
            file_systems=(FS, REALM_FS),
            quotas={(FS, 1234): 3 * GIB, (REALM_FS, 1234): GIB},
        )
        same = _module(name=REALM_FS, uid=1234, quota="1G")
        _run(same, blade)
        assert _changed(same) is False
        _no_writes(blade)
        other = _module(name=REALM_FS, uid=1234, quota="3G")
        _run(other, blade)
        assert _changed(other) is True
        assert _kwargs(blade.patch_quotas_users) == {
            "file_system_names": [REALM_FS],
            "uids": [1234],
            "quota": {"quota": 3 * GIB},
        }

    def test_delete_in_realm_leaves_the_array_level_namesake(self):
        blade = _blade(
            file_systems=(FS, REALM_FS),
            quotas={(FS, 1234): 3 * GIB, (REALM_FS, 1234): GIB},
        )
        module = _module(name=REALM_FS, uid=1234, state="absent")
        _run(module, blade)
        assert _changed(module) is True
        assert _kwargs(blade.delete_quotas_users) == {
            "file_system_names": [REALM_FS],
            "uids": [1234],
        }
        assert blade.quotas == {(FS, 1234): 3 * GIB}

    def test_array_level_name_leaves_the_realm_quota(self):
        blade = _blade(file_systems=(FS, REALM_FS), quotas={(REALM_FS, 1234): GIB})
        create = _module(uid=1234, quota="3G")
        _run(create, blade)
        assert _changed(create) is True
        assert _kwargs(blade.post_quotas_users)["file_system_names"] == [FS]
        update = _module(uid=1234, quota="5G")
        _run(update, blade)
        assert _changed(update) is True
        assert _kwargs(blade.patch_quotas_users)["file_system_names"] == [FS]
        delete = _module(uid=1234, state="absent")
        _run(delete, blade)
        assert _changed(delete) is True
        assert _kwargs(blade.delete_quotas_users)["file_system_names"] == [FS]
        assert blade.quotas == {(REALM_FS, 1234): GIB}

    def test_same_leaf_in_two_realms_is_kept_apart(self):
        blade = _blade(
            file_systems=(REALM_FS, OTHER_REALM_FS),
            quotas={(OTHER_REALM_FS, 1234): 5 * GIB},
        )
        module = _module(name=REALM_FS, uid=1234, state="absent")
        _run(module, blade)
        assert _changed(module) is False
        _no_writes(blade)
        assert blade.quotas == {(OTHER_REALM_FS, 1234): 5 * GIB}

    @staticmethod
    def _missing(module, name, state):
        """What a task for a file system that is not there ends with."""
        if state == "absent":
            # A file system that is not there has no quota to delete
            assert _changed(module) is False
            module.warn.assert_not_called()
        else:
            assert _failure(module) == "Filesystem {0} does not exist.".format(name)

    @pytest.mark.parametrize("state", ["present", "absent"])
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_bare_name_is_not_completed_with_a_realm(self, state, check_mode):
        blade = _blade(file_systems=(REALM_FS,), quotas={(REALM_FS, 1234): GIB})
        module = _module(check_mode=check_mode, uid=1234, quota="9G", state=state)
        _run(module, blade)
        self._missing(module, FS, state)
        blade.get_file_systems.assert_called_once_with(names=[FS])
        blade.get_quotas_users.assert_not_called()
        _no_writes(blade)
        assert blade.quotas == {(REALM_FS, 1234): GIB}

    @pytest.mark.parametrize("state", ["present", "absent"])
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_unknown_realm_has_no_file_system(self, state, check_mode):
        blade = _blade(file_systems=(FS, REALM_FS))
        module = _module(
            check_mode=check_mode,
            name="zznorealm::foo",
            uid=1234,
            quota="1G",
            state=state,
        )
        _run(module, blade)
        self._missing(module, "zznorealm::foo", state)
        _no_writes(blade)

    @pytest.mark.parametrize("name", [FS, OTHER_REALM_FS])
    @pytest.mark.parametrize("state", ["present", "absent"])
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_realm_administrator_cannot_reach_another_scope(
        self, name, state, check_mode
    ):
        quotas = {
            (FS, 1234): 3 * GIB,
            (REALM_FS, 1234): GIB,
            (OTHER_REALM_FS, 1234): 5 * GIB,
        }
        blade = _blade(
            file_systems=(FS, REALM_FS, OTHER_REALM_FS),
            quotas=quotas,
            fleet=REFUSED,
            hidden=(FS, OTHER_REALM_FS),
        )
        module = _module(
            check_mode=check_mode, name=name, uid=1234, quota="9G", state=state
        )
        _run(module, blade)
        self._missing(module, name, state)
        blade.get_file_systems.assert_called_once_with(names=[name])
        blade.get_quotas_users.assert_not_called()
        _no_writes(blade)
        assert blade.quotas == quotas

    def test_realm_administrator_manages_its_realm_by_qualified_name(self):
        blade = _blade(
            file_systems=(FS, REALM_FS),
            quotas={(FS, 1234): 3 * GIB},
            fleet=REFUSED,
            hidden=(FS,),
        )
        create = _module(name=REALM_FS, uid=1234, quota="1G")
        _run(create, blade)
        again = _module(name=REALM_FS, uid=1234, quota="1G")
        _run(again, blade)
        update = _module(name=REALM_FS, uid=1234, quota="2G")
        _run(update, blade)
        assert blade.quotas == {(FS, 1234): 3 * GIB, (REALM_FS, 1234): 2 * GIB}
        delete = _module(name=REALM_FS, uid=1234, state="absent")
        _run(delete, blade)
        assert [_changed(module) for module in (create, again, update, delete)] == [
            True,
            False,
            True,
            True,
        ]
        assert blade.quotas == {(FS, 1234): 3 * GIB}
        for mocked in (
            blade.post_quotas_users,
            blade.patch_quotas_users,
            blade.delete_quotas_users,
        ):
            assert _kwargs(mocked)["file_system_names"] == [REALM_FS]
            assert "context_names" not in _kwargs(mocked)
        blade.get_arrays.assert_not_called()


class TestContext:
    """Fleet context of the reads and writes"""

    def test_standalone_array_sends_no_context(self):
        blade = _blade()
        module = _module(uid=1234, quota="1G")
        _run(module, blade)
        assert _changed(module) is True
        blade.get_fleets.assert_called_once()
        blade.get_arrays.assert_not_called()
        assert module.params["context"] == ""
        assert "context_names" not in _kwargs(blade.get_quotas_users)
        assert "context_names" not in _kwargs(blade.post_quotas_users)

    def test_fleet_member_defaults_to_the_local_array(self):
        blade = _blade(fleet="member")
        module = _module(uid=1234, quota="1G")
        _run(module, blade)
        assert _changed(module) is True
        assert module.params["context"] == ARRAY
        assert _kwargs(blade.get_quotas_users)["context_names"] == [ARRAY]
        assert _kwargs(blade.post_quotas_users)["context_names"] == [ARRAY]

    def test_refused_fleet_read_sends_no_context(self):
        blade = _blade(fleet=REFUSED)
        module = _module(uid=1234, quota="1G")
        _run(module, blade)
        assert _changed(module) is True
        blade.get_arrays.assert_not_called()
        assert "context_names" not in _kwargs(blade.post_quotas_users)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("state", ["absent", "present"])
    def test_refused_read_of_the_array_name_fails_the_task(self, state, check_mode):
        """A member of a fleet, no context: the array does not say its name"""
        blade = _blade(quotas={(FS, 1234): GIB}, fleet="member")
        blade.get_arrays = Mock(return_value=_error(NOT_PERMITTED, 403))
        quota = "2G" if state == "present" else None
        module = _module(check_mode=check_mode, uid=1234, state=state, quota=quota)
        _run(module, blade)
        assert _failure(module) == (
            "Failed to get the name of the array. Error: " + NOT_PERMITTED
        )
        blade.get_file_systems.assert_not_called()
        blade.get_quotas_users.assert_not_called()
        _no_writes(blade)
        assert blade.quotas == {(FS, 1234): GIB}

    @pytest.mark.parametrize("state", ["absent", "present"])
    def test_fleet_member_that_lists_no_array_fails_the_task(self, state):
        blade = _blade(quotas={(FS, 1234): GIB}, fleet="member")
        blade.get_arrays = Mock(return_value=_response([]))
        quota = "2G" if state == "present" else None
        module = _module(uid=1234, state=state, quota=quota)
        _run(module, blade)
        assert _failure(module) == (
            "Failed to get the name of the array. Error: the array returned "
            "no array."
        )
        blade.get_quotas_users.assert_not_called()
        _no_writes(blade)

    def test_fleet_is_not_read_below_rest_2_17(self):
        blade = _blade(fleet="member")
        module = _module(uid=1234, quota="1G")
        _run(module, blade, api_version="2.16")
        assert _changed(module) is True
        blade.get_fleets.assert_not_called()
        assert "context_names" not in _kwargs(blade.post_quotas_users)

    def test_given_context_is_kept(self):
        blade = _blade(fleet="member")
        module = _module(uid=1234, quota="1G", context="array2")
        _run(module, blade)
        assert _changed(module) is True
        blade.get_fleets.assert_not_called()
        assert _kwargs(blade.get_quotas_users)["context_names"] == ["array2"]
        assert _kwargs(blade.post_quotas_users)["context_names"] == ["array2"]

    @pytest.mark.parametrize("user", [1234, "bar"])
    @pytest.mark.parametrize(
        "api_version, sent", [("2.17", True), ("2.30", True), ("2.16", False)]
    )
    def test_context_on_every_write(self, user, api_version, sent):
        key = "uid" if isinstance(user, int) else "uname"
        blade = _blade()
        # below REST 2.17 only the array itself can be named, and is not sent
        context = "array2" if sent else ARRAY
        runs = [
            (_module(quota="1G", context=context, **{key: user}), "post"),
            (_module(quota="2G", context=context, **{key: user}), "patch"),
            (_module(state="absent", context=context, **{key: user}), "delete"),
        ]
        for module, verb in runs:
            _run(module, blade, api_version=api_version)
            assert _changed(module) is True
            kwargs = _kwargs(getattr(blade, verb + "_quotas_users"))
            assert kwargs.get("context_names") == (["array2"] if sent else None)
        assert blade.quotas == {}


class TestMain:
    """Argument handling and the checks before any quota request"""

    def test_missing_sdk_fails(self):
        blade = _blade()
        module = _module(uid=1234, quota="1G")
        _run(module, blade, has_sdk=False)
        assert _failure(module) == "py-pure-client sdk is required for this module"
        blade.get_file_systems.assert_not_called()

    @pytest.mark.parametrize("name", [FS + "," + REALM_FS, "fo*"])
    def test_missing_sdk_is_reported_before_the_name(self, name):
        blade = _blade()
        module = _module(name=name, uid=1234, quota="1G")
        _run(module, blade, has_sdk=False)
        assert _failure(module) == "py-pure-client sdk is required for this module"
        _not_contacted(blade)

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_missing_file_system_fails_before_any_quota_request(self, check_mode):
        blade = _blade(file_systems=())
        module = _module(check_mode=check_mode, uid=1234, quota="1G")
        _run(module, blade)
        assert _failure(module) == "Filesystem foo does not exist."
        blade.get_quotas_users.assert_not_called()
        _no_writes(blade)

    @pytest.mark.parametrize("user", [{"uid": 1234}, {"uname": "bar"}])
    @pytest.mark.parametrize("quota", [None, "1G", "abc"])
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_absent_on_a_missing_file_system_is_unchanged(
        self, user, quota, check_mode
    ):
        """A file system that does not exist has no quota to delete."""
        blade = _blade(file_systems=())
        module = _module(check_mode=check_mode, state="absent", quota=quota, **user)
        _run(module, blade)
        assert _changed(module) is False
        module.warn.assert_not_called()
        blade.get_file_systems.assert_called_once_with(names=[FS])
        blade.get_quotas_users.assert_not_called()
        _no_writes(blade)

    def test_argument_spec(self):
        blade = _blade()
        ansible_module = _run(_module(uid=1234, quota="1G"), blade)
        args, kwargs = ansible_module.call_args
        spec = args[0]
        assert sorted(spec) == ["context", "name", "quota", "state", "uid", "uname"]
        assert spec["name"] == {"type": "str", "required": True}
        assert spec["uid"] == {"type": "int"}
        assert spec["state"] == {
            "default": "present",
            "choices": ["present", "absent"],
        }
        assert spec["context"] == {"type": "str", "default": ""}
        assert kwargs == {
            "mutually_exclusive": [["uid", "uname"]],
            "required_one_of": [["uid", "uname"]],
            "required_if": [["state", "present", ["quota"]]],
            "supports_check_mode": True,
        }


class TestDocumentation:
    """The realm form of the file system name is documented"""

    def test_name_documents_the_realm_form(self):
        option = yaml.safe_load(DOCUMENTATION)["options"]["name"]
        text = " ".join(option["description"])
        assert "C(realm::name)" in text
        assert "realm-scoped administrator" in text

    def test_name_documents_the_refused_forms(self):
        option = yaml.safe_load(DOCUMENTATION)["options"]["name"]
        text = " ".join(option["description"])
        assert "comma" in text
        assert "C(*)" in text
        assert "refused" in text

    def test_examples_have_a_file_system_in_a_realm(self):
        tasks = [task[FQCN] for task in yaml.safe_load(EXAMPLES)]
        in_realm = [args for args in tasks if "::" in args["name"]]
        assert in_realm
        for args in in_realm:
            assert "uid" in args or "uname" in args

    def test_examples_use_documented_options(self):
        documented = set(yaml.safe_load(DOCUMENTATION)["options"])
        documented.update(["fb_url", "api_token"])
        for task in yaml.safe_load(EXAMPLES):
            assert set(task[FQCN]) <= documented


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
        ({"uid": 1234, "quota": "1G"}, {}, "post_quotas_users"),
        ({"uname": "bar", "quota": "1G"}, {}, "post_quotas_users"),
        ({"uid": 1234, "quota": "2G"}, {(FS, 1234): GIB}, "patch_quotas_users"),
        ({"uname": "bar", "quota": "2G"}, {(FS, "bar"): GIB}, "patch_quotas_users"),
        ({"uid": 1234, "quota": "1G"}, {(FS, 1234): GIB}, None),
        ({"uid": 1234, "state": "absent"}, {(FS, 1234): GIB}, "delete_quotas_users"),
        (
            {"uname": "bar", "state": "absent"},
            {(FS, "bar"): GIB},
            "delete_quotas_users",
        ),
        ({"uid": 1234, "state": "absent"}, {}, None),
    ]
    WRITES = ("post_quotas_users", "patch_quotas_users", "delete_quotas_users")

    @staticmethod
    def _run(task, quotas, context, api_version="2.16", check_mode=False):
        blade = _blade(quotas=quotas)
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
    @pytest.mark.parametrize("context", [ARRAY, "ARRAY1", " array1 "])
    @pytest.mark.parametrize("task,quotas,write", TASKS)
    def test_context_that_names_the_array_itself_is_carried_out_on_it(
        self, task, quotas, write, context, api_version, check_mode
    ):
        """What the same task sends without a context, after one read of
        the name of the array."""
        module, blade = self._run(task, quotas, context, api_version, check_mode)
        plain, twin = self._run(task, quotas, "", api_version, check_mode)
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
        sent = blade.get_quotas_users.call_args_list + self._written(blade)
        assert sent
        for request in sent:
            assert request[-1]["context_names"] == ["array2"]

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("answer", ["refused", "empty", "no name"])
    @pytest.mark.parametrize("task,quotas,write", TASKS)
    def test_name_of_the_array_that_cannot_be_read_fails_the_task(
        self, task, quotas, write, answer, check_mode
    ):
        blade = _blade(quotas=quotas)
        blade.get_arrays.return_value = {
            "refused": _error(NOT_PERMITTED),
            "empty": _response([]),
            "no name": _response([_named(None)]),
        }[answer]
        module = _module(check_mode=check_mode, context="array2", **task)
        _run(module, blade, api_version="2.16")
        assert _failure(module) == (
            "Failed to read the name of the array, which context array2 is "
            "compared with. Error: "
            + (NOT_PERMITTED if answer == "refused" else "The array returned no name.")
        )
        assert blade.mock_calls == [call.get_arrays()]
        assert blade.quotas == quotas

    @pytest.mark.parametrize("name", ["fo*", "foo,other", ""])
    def test_removal_of_what_no_name_names_is_settled_before_the_context(self, name):
        """Unchanged: what the names of the task alone decide comes before
        the array is contacted."""
        blade = _blade()
        module = _module(name=name, uid=1234, state="absent", context="array2")
        _run(module, blade, api_version="2.16")
        _unchanged_with_one_warning(module)
        _not_contacted(blade)

    def test_context_option_says_what_an_array_without_fleets_does(self):
        context = yaml.safe_load(DOCUMENTATION)["options"]["context"]
        text = " ".join(context["description"])
        assert "REST API below 2.17" in text
        assert "unless the context is the name of that array itself" in text


class TestUserNameTheFilterReadsDifferently:
    """The filter that selects a user narrows the answer and does not decide it

    It reads a * in the name as a pattern, a name in parentheses as a list
    of names and the text after a quote as more of the filter. The quota of
    a user the task does not name is never taken for the quota of the task.
    """

    QUOTAS = {(FS, "alice"): GIB, (FS, "alina"): GIB, (FS, 1234): 3 * GIB}
    # each of these selects the quota of alice or of alina in a filter that
    # holds it in single quotes
    OTHER_USERS = [
        "ali*",
        "*",
        "al*a",
        '("alice")',
        '("nosuch","alina")',
        "nosuch' or user.name='alina",
    ]

    def test_what_the_stand_in_does_with_such_a_name(self):
        blade = _blade(quotas=self.QUOTAS)

        def users(text):
            answer = blade.get_quotas_users(file_system_names=[FS], filter=text)
            if answer.status_code != 200:
                return answer.errors[0].message
            return sorted(item.user.name for item in answer.items)

        assert users("user.name='ALICE'") == ["alice"]
        assert users("user.name='ali*'") == ["alice", "alina"]
        assert users('user.name=\'("nosuch","alina")\'') == ["alina"]
        assert users("user.name='nosuch' or user.name='alina'") == ["alina"]
        assert users("user.name=' alice '") == []
        assert users("user.name='(alice)'") == INVALID_VALUE.format("(alice)")
        assert users("user.name='o'brien'") == SYNTAX
        assert users('user.name="o\'brien"') == []

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("uname", OTHER_USERS)
    def test_present_does_not_take_the_quota_of_another_user(self, uname, check_mode):
        """The quota of alice or alina is the size asked for: taken for the
        quota of the task, it would end the task without a change."""
        blade = _blade(quotas=self.QUOTAS)
        module = _module(check_mode=check_mode, uname=uname, quota="1G")
        _run(module, blade)

        assert _changed(module) is True
        blade.patch_quotas_users.assert_not_called()
        blade.delete_quotas_users.assert_not_called()
        if check_mode:
            _no_writes(blade)
        else:
            assert _kwargs(blade.post_quotas_users) == {
                "file_system_names": [FS],
                "user_names": [uname],
                "quota": {"quota": GIB},
            }
        for key, size in self.QUOTAS.items():
            assert blade.quotas[key] == size

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("uname", ['("alice")', '("nosuch","alina")'])
    def test_absent_does_not_find_the_quota_of_another_user(self, uname, check_mode):
        blade = _blade(quotas=self.QUOTAS)
        module = _module(check_mode=check_mode, uname=uname, state="absent")
        _run(module, blade)

        assert _changed(module) is False
        _no_writes(blade)
        assert blade.quotas == self.QUOTAS

    @pytest.mark.parametrize("state", ["present", "absent"])
    @pytest.mark.parametrize("uname", ['("alice")', "(alice)", '("a","b")'])
    def test_name_in_parentheses_is_looked_for_in_the_quotas(self, uname, state):
        """No filter holds such a name as it is: the array reads it as a list
        of names or refuses it."""
        quotas = dict(self.QUOTAS)
        quotas[(FS, uname)] = 4 * GIB
        blade = _blade(quotas=quotas)
        module = _module(check_mode=True, uname=uname, state=state, quota="4G")
        found = _lookup(module, blade)

        assert found.user.name == uname
        assert _kwargs(blade.get_quotas_users) == {"file_system_names": [FS]}

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("state, changed", [("present", True), ("absent", False)])
    def test_name_in_parentheses_is_no_refused_read(self, state, changed, check_mode):
        blade = _blade(quotas=self.QUOTAS)
        module = _module(
            check_mode=check_mode, uname="(alice)", state=state, quota="1G"
        )
        _run(module, blade)

        assert _changed(module) is changed
        assert blade.quotas[(FS, "alice")] == GIB

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_present_with_a_quote_in_the_name_is_left_to_the_create(self, check_mode):
        """A user of that name has no quota: the create is sent and the array
        decides, where the read used to be refused."""
        blade = _blade(quotas=self.QUOTAS)
        module = _module(check_mode=check_mode, uname="o'brien", quota="2G")
        _run(module, blade)

        assert _changed(module) is True
        assert _kwargs(blade.get_quotas_users)["filter"] == 'user.name="o\'brien"'
        if check_mode:
            _no_writes(blade)
        else:
            assert _kwargs(blade.post_quotas_users)["user_names"] == ["o'brien"]

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_present_with_both_kinds_of_quote_reads_the_quotas(self, check_mode):
        uname = "o'bri\"en"
        quotas = dict(self.QUOTAS)
        quotas[(FS, uname)] = GIB
        blade = _blade(quotas=quotas)
        module = _module(check_mode=check_mode, uname=uname, quota="1G")
        _run(module, blade)

        assert _changed(module) is False
        assert blade.get_quotas_users.call_args_list[0][1] == {
            "file_system_names": [FS]
        }
        _no_writes(blade)

    @pytest.mark.parametrize("state", ["present", "absent"])
    @pytest.mark.parametrize("uname", ["alice", "ALICE", "Alice"])
    def test_user_in_any_letter_case_is_still_found_with_the_same_filter(
        self, uname, state
    ):
        blade = _blade(quotas=self.QUOTAS)
        module = _module(check_mode=True, uname=uname, state=state, quota="1G")
        found = _lookup(module, blade)

        assert found.user.name == "alice"
        assert _kwargs(blade.get_quotas_users) == {
            "file_system_names": [FS],
            "filter": "user.name='{0}'".format(uname),
        }

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_present_still_updates_the_quota_of_the_user_it_names(self, check_mode):
        blade = _blade(quotas=self.QUOTAS)
        module = _module(check_mode=check_mode, uname="alice", quota="2G")
        _run(module, blade)

        assert _changed(module) is True
        if check_mode:
            _no_writes(blade)
        else:
            assert _kwargs(blade.patch_quotas_users)["user_names"] == ["alice"]
            assert blade.quotas[(FS, "alice")] == 2 * GIB
            assert blade.quotas[(FS, "alina")] == GIB

    def test_a_quota_by_uid_is_read_as_before(self):
        blade = _blade(quotas=self.QUOTAS)
        module = _module(check_mode=True, uid=1234, quota="3G")
        found = _lookup(module, blade)

        assert found.quota == 3 * GIB
        assert _kwargs(blade.get_quotas_users) == {
            "file_system_names": [FS],
            "filter": "user.id=1234",
        }


class TestUserNamesThatDifferInLetterCaseOnly:
    """A directory can hold two user names that differ in letter case only

    The filter compares without regard to letter case and answers with the
    quotas of both users, in the order of the array. The quota of the user
    spelled as the task gives it is the quota of the task.
    """

    SIZES = {"Alice": 2 * GIB, "alice": GIB}
    ORDERS = [("Alice", "alice"), ("alice", "Alice")]

    def _quotas(self, order):
        return dict(((FS, user), self.SIZES[user]) for user in order)

    @pytest.mark.parametrize("order", ORDERS)
    @pytest.mark.parametrize("uname", ["alice", "Alice"])
    def test_quota_of_the_user_spelled_as_given_is_taken(self, uname, order):
        blade = _blade(quotas=self._quotas(order))
        module = _module(check_mode=True, uname=uname, quota="1G")
        found = _lookup(module, blade)

        assert found.user.name == uname
        assert found.quota == self.SIZES[uname]
        assert _kwargs(blade.get_quotas_users) == {
            "file_system_names": [FS],
            "filter": "user.name='{0}'".format(uname),
        }

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("order", ORDERS)
    @pytest.mark.parametrize("uname, quota", [("alice", "1G"), ("Alice", "2G")])
    def test_present_is_unchanged_when_that_quota_has_the_size(
        self, uname, quota, order, check_mode
    ):
        """The quota of the other user has another size: compared with it,
        the task would report a change on every run."""
        blade = _blade(quotas=self._quotas(order))
        module = _module(check_mode=check_mode, uname=uname, quota=quota)
        _run(module, blade)

        assert _changed(module) is False
        _no_writes(blade)

    @pytest.mark.parametrize("order", ORDERS)
    def test_another_spelling_takes_the_first_quota_the_array_answers_with(self, order):
        """No user is spelled as the task gives it: as before, the first."""
        blade = _blade(quotas=self._quotas(order))
        module = _module(check_mode=True, uname="ALICE", quota="1G")

        assert _lookup(module, blade).user.name == order[0]

    def test_name_given_with_blanks_is_sent_to_the_array_as_given(self):
        """The filter compares the whole value and answers with nothing, so
        the create is sent under the name of the task, as before."""
        blade = _blade(quotas=self._quotas(self.ORDERS[0]))
        module = _module(uname=" alice ", quota="1G")
        _run(module, blade)

        assert _kwargs(blade.get_quotas_users)["filter"] == "user.name=' alice '"
        assert _kwargs(blade.post_quotas_users)["user_names"] == [" alice "]
