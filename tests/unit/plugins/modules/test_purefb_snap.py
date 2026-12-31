# Copyright: (c) 2026, Everpure Ansible Team <pure-ansible-team@everpuredata.com>
# GNU General Public License v3.0+ (see COPYING.GPLv3 or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Unit tests for the purefb_snap module (reads, state=present, restore and copy)."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import importlib
import re
import sys
import multiprocessing
import ctypes
from contextlib import ExitStack
from fnmatch import fnmatchcase
from unittest.mock import DEFAULT, Mock, call, patch, MagicMock

import pytest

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

from plugins.modules.purefb_snap import (
    main,
    get_fssnapshot,
    get_target_filesystem,
    _check_copy_scope,
    _check_names,
    _first_item,
    _get_filesystem,
    get_copy_of,
    _is_copy_of,
    _realm_of,
    _sdk_sends_keep_for,
    COPY_API_VERSION,
)
from plugins.module_utils.version import LooseVersion as RealLooseVersion

MODULE = "plugins.modules.purefb_snap"

# IDs as the array reports them: opaque and different for filesystems that
# share a name in different realms.
FS_ID = "10000000-0000-4000-8000-000000000001"
TWIN_ID = "10000000-0000-4000-8000-000000000002"
COPY_ID = "10000000-0000-4000-8000-000000000003"

FS_MISSING = "File system does not exist."
SNAP_MISSING = "Snapshot does not exist."
REFUSED = "Operation not permitted."
NO_ARRAY = "Cannot find array in fleet"
NO_MATCH = "No matching file systems or snapshots found."
# The read of the copies of the source filesystem
COPIES_OF_FS = "source.id='{0}'".format(FS_ID)


class ExitJson(Exception):
    """Raised by the mocked exit_json so main() stops like the real one."""


class FailJson(Exception):
    """Raised by the mocked fail_json so main() stops like the real one."""


def _module(**overrides):
    params = {
        "name": "fs",
        "suffix": "snap",
        "now": False,
        "target": None,
        "target_fs": "fs-copy",
        "eradicate": False,
        "state": "copy",
        "detach_policies": None,
        "detach_all_policies": False,
        "latest_replica": False,
        "context": "",
        "keep_for": None,
    }
    params.update(overrides)
    module = Mock()
    module.check_mode = False
    module.params = params
    module.exit_json.side_effect = ExitJson
    module.fail_json.side_effect = FailJson
    return module


def _response(items=None, status_code=200, error=None):
    res = Mock()
    res.status_code = status_code
    res.items = items if items is not None else []
    res.errors = [Mock(message=error)] if error else []
    return res


def _error_message(res, default="Unknown error"):
    """What get_error_message of module_utils.common returns for a response"""
    errors = getattr(res, "errors", None)
    if errors:
        return errors[0].message
    return default


def _context_not_in_fleet(response, context):
    """context_not_in_fleet of module_utils.common itself"""
    common = importlib.import_module("plugins.module_utils.common")
    return common.context_not_in_fleet(response, context)


def _as_the_array_reads(blade, *snapshots):
    """Answer the read of snapshots by name the way the array reads a name.

    A comma separates names, an empty entry is dropped, * makes a pattern,
    and neither letter case nor white space around a name matters.
    """

    def get_snapshots(**kwargs):
        parts = [part.strip() for part in kwargs["names_or_owner_names"][0].split(",")]
        found = []
        for part in [part for part in parts if part]:
            hits = [
                snap
                for snap in snapshots
                if fnmatchcase(snap.name.lower(), part.lower())
            ]
            if not hits:
                return _response([], 400, NO_MATCH if "*" in part else SNAP_MISSING)
            found.extend(hit for hit in hits if hit not in found)
        return _response(found)

    blade.get_file_system_snapshots.side_effect = get_snapshots


def _snapshot(name="fs.snap", destroyed=False, created=1):
    snap = Mock()
    snap.name = name
    snap.destroyed = destroyed
    snap.created = created
    return snap


def _filesystem(name="fs", destroyed=False, fs_id=FS_ID, promotion_status="promoted"):
    """A filesystem that is not a copy: the array reports an empty source."""
    fsys = Mock()
    fsys.id = fs_id
    fsys.name = name
    fsys.destroyed = destroyed
    fsys.promotion_status = promotion_status
    fsys.source = Mock()
    fsys.source.id = None
    fsys.source.name = None
    fsys.source.display_name = None
    fsys.source.is_local = True
    return fsys


def _copy(
    name="fs-copy",
    of="fs",
    source_id=FS_ID,
    destroyed=False,
    promotion_status="promoted",
):
    """A filesystem copy as the array reports it.

    source.name is the name of the source without its realm, in the letter
    case the source was created with, source.display_name its full name and
    source.id the ID of the source filesystem.
    """
    fsys = _filesystem(
        name=name,
        destroyed=destroyed,
        fs_id=COPY_ID,
        promotion_status=promotion_status,
    )
    fsys.source.id = source_id
    fsys.source.name = of.rpartition("::")[2]
    fsys.source.display_name = of
    return fsys


def _connection(name="remote1", status="connected"):
    connection = Mock()
    connection.remote = Mock()
    connection.remote.name = name
    connection.status = status
    return connection


def _blade(snapshots=None, target=None, post_status=200, copies=None):
    """A client whose reads answer as the array does.

    A filesystem or snapshot that does not exist is a 400 with the array's
    message, not an empty listing. A read of filesystems with a filter
    lists the filesystems that match, here the copies of the source, and
    is an empty listing when there are none.
    """
    blade = Mock()
    blade.get_fleets.return_value = _response([])
    if snapshots:
        blade.get_file_system_snapshots.return_value = _response(snapshots)
    else:
        blade.get_file_system_snapshots.return_value = _response([], 400, SNAP_MISSING)
    if target:
        blade.get_file_systems.return_value = _response([target])
    else:
        blade.get_file_systems.return_value = _response([], 400, FS_MISSING)

    def file_systems(**kwargs):
        # A read by name answers with return_value, which a test may replace
        if "filter" in kwargs:
            return _response(list(copies or []))
        return DEFAULT

    blade.get_file_systems.side_effect = file_systems
    blade.post_file_systems.return_value = _response(
        [_copy(promotion_status="promoting")], post_status
    )
    blade.post_file_system_snapshots.return_value = _response([])
    blade.get_array_connections.return_value = _response([_connection()])
    return blade


def _fail_msg(module):
    return module.fail_json.call_args.kwargs["msg"]


def _patched(cls):
    """Give the tests of a class the real helpers the module imports."""
    for name, new in (
        (".LooseVersion", RealLooseVersion),
        (".get_rest_api_version", Mock(return_value="2.30")),
        (".get_error_message", _error_message),
        (".context_not_in_fleet", _context_not_in_fleet),
    ):
        cls = patch(MODULE + name, new)(cls)
    return cls


def _run_main(
    module,
    blade,
    filesystem,
    api_version="2.30",
    expect=ExitJson,
    real_read=False,
    sdk_keep_for=True,
):
    """Run main() with its collaborators patched.

    main() always ends in exit_json or fail_json, which the mocked module
    turns into ExitJson / FailJson. The source filesystem is the one given
    unless real_read is set, in which case main() reads it from the client.
    sdk_keep_for is what the installed SDK does with keep_for: sends it or
    leaves it out.
    Returns the patched AnsibleModule, get_system, FileSystemPost, Reference
    and FileSystemSnapshotPost mocks in a dict so tests can check what was
    sent.
    """
    with ExitStack() as stack:
        ansible_module = stack.enter_context(
            patch(MODULE + ".AnsibleModule", return_value=module)
        )
        get_system = stack.enter_context(
            patch(MODULE + ".get_system", return_value=blade)
        )
        if not real_read:
            stack.enter_context(
                patch(MODULE + "._get_filesystem", return_value=filesystem)
            )
        stack.enter_context(
            patch(MODULE + ".get_rest_api_version", return_value=api_version)
        )
        stack.enter_context(patch(MODULE + ".get_error_message", _error_message))
        stack.enter_context(
            patch(MODULE + ".context_not_in_fleet", _context_not_in_fleet)
        )
        stack.enter_context(patch(MODULE + ".LooseVersion", RealLooseVersion))
        stack.enter_context(patch(MODULE + ".HAS_PYPURECLIENT", True))
        stack.enter_context(
            patch(MODULE + "._sdk_sends_keep_for", return_value=sdk_keep_for)
        )
        fs_post = stack.enter_context(patch(MODULE + ".FileSystemPost"))
        reference = stack.enter_context(patch(MODULE + ".Reference"))
        snap_post = stack.enter_context(patch(MODULE + ".FileSystemSnapshotPost"))
        with pytest.raises(expect):
            main()
    return {
        "ansible_module": ansible_module,
        "get_system": get_system,
        "fs_post": fs_post,
        "reference": reference,
        "snap_post": snap_post,
    }


class TestRealmOf:
    """_realm_of returns the realm a name places its object in"""

    @pytest.mark.parametrize(
        "name, realm",
        [("fs", ""), ("realm1::fs", "realm1"), ("Realm1::fs.snap", "Realm1")],
    )
    def test_realm_of(self, name, realm):
        assert _realm_of(name) == realm


@_patched
class TestFirstItem:
    """_first_item tells an absent object from a read that failed"""

    def test_returns_first_item(self):
        module = _module()
        item = _filesystem()
        assert _first_item(module, _response([item, _filesystem()]), "x") is item
        module.fail_json.assert_not_called()

    def test_returns_none_for_empty_listing(self):
        """A realm-scoped administrator gets an empty listing for a bare name"""
        module = _module()
        assert _first_item(module, _response([]), "x") is None
        module.fail_json.assert_not_called()

    @pytest.mark.parametrize("error", [FS_MISSING, SNAP_MISSING])
    def test_returns_none_when_array_says_does_not_exist(self, error):
        module = _module()
        assert _first_item(module, _response([], 400, error), "x") is None
        module.fail_json.assert_not_called()

    @pytest.mark.parametrize(
        "error",
        [
            REFUSED,
            "Operation not permitted. Authorization for 'read' on "
            "'file-systems' is required.",
        ],
    )
    def test_fails_with_array_message_on_any_other_answer(self, error):
        module = _module()
        with pytest.raises(FailJson):
            _first_item(module, _response([], 403, error), "filesystem fs")
        assert _fail_msg(module) == "Failed to get filesystem fs. Error: " + error


@_patched
class TestGetFilesystem:
    """_get_filesystem reads the source filesystem by name"""

    def test_returns_first_item(self):
        module = _module(name="realm1::fs")
        source = _filesystem(name="realm1::fs")
        blade = _blade(target=source)
        assert _get_filesystem(module, blade) is source
        blade.get_file_systems.assert_called_once_with(names=["realm1::fs"])

    def test_passes_context(self):
        module = _module(context="member1")
        blade = _blade(target=_filesystem())
        _get_filesystem(module, blade)
        blade.get_file_systems.assert_called_once_with(
            names=["fs"], context_names=["member1"]
        )

    def test_returns_none_when_missing(self):
        module = _module()
        assert _get_filesystem(module, _blade()) is None
        module.fail_json.assert_not_called()

    def test_fails_when_the_read_is_refused(self):
        module = _module()
        blade = _blade()
        blade.get_file_systems.return_value = _response([], 403, REFUSED)
        with pytest.raises(FailJson):
            _get_filesystem(module, blade)
        assert _fail_msg(module) == "Failed to get filesystem fs. Error: " + REFUSED


@_patched
class TestGetFssnapshot:
    """get_fssnapshot reads the snapshot named by name and suffix"""

    def test_returns_first_item(self):
        module = _module(name="realm1::fs")
        snap = _snapshot(name="realm1::fs.snap")
        blade = _blade(snapshots=[snap])
        assert get_fssnapshot(module, blade) is snap
        blade.get_file_system_snapshots.assert_called_once_with(
            names_or_owner_names=["realm1::fs.snap"]
        )

    def test_passes_context(self):
        module = _module(context="member1")
        blade = _blade(snapshots=[_snapshot()])
        get_fssnapshot(module, blade)
        blade.get_file_system_snapshots.assert_called_once_with(
            names_or_owner_names=["fs.snap"], context_names=["member1"]
        )

    @pytest.mark.parametrize("error", [SNAP_MISSING, FS_MISSING])
    def test_returns_none_when_missing(self, error):
        """Neither the snapshot nor, by owner, its filesystem exists"""
        module = _module()
        blade = _blade()
        blade.get_file_system_snapshots.return_value = _response([], 400, error)
        assert get_fssnapshot(module, blade) is None
        module.fail_json.assert_not_called()

    def test_fails_when_the_read_is_refused(self):
        module = _module()
        blade = _blade()
        blade.get_file_system_snapshots.return_value = _response([], 403, REFUSED)
        with pytest.raises(FailJson):
            get_fssnapshot(module, blade)
        assert _fail_msg(module) == "Failed to get snapshot fs.snap. Error: " + REFUSED


@_patched
class TestGetTargetFilesystem:
    """get_target_filesystem looks the target up by target_fs"""

    def test_returns_first_item(self):
        module = _module()
        target = _copy()
        blade = _blade(target=target)
        assert get_target_filesystem(module, blade) is target
        blade.get_file_systems.assert_called_once_with(names=["fs-copy"])

    def test_returns_none_when_missing(self):
        module = _module()
        assert get_target_filesystem(module, _blade()) is None
        module.fail_json.assert_not_called()

    def test_returns_none_for_empty_listing(self):
        module = _module()
        blade = _blade()
        blade.get_file_systems.return_value = _response([])
        assert get_target_filesystem(module, blade) is None

    def test_fails_when_the_read_is_refused(self):
        """A refused read is not taken to mean the target is free"""
        module = _module()
        blade = _blade()
        blade.get_file_systems.return_value = _response([], 403, REFUSED)
        with pytest.raises(FailJson):
            get_target_filesystem(module, blade)
        assert _fail_msg(module) == (
            "Failed to get filesystem fs-copy. Error: " + REFUSED
        )

    def test_passes_context(self):
        module = _module(context="member1")
        blade = _blade()
        get_target_filesystem(module, blade)
        blade.get_file_systems.assert_called_once_with(
            names=["fs-copy"], context_names=["member1"]
        )


@_patched
class TestGetCopyOf:
    """get_copy_of reads the filesystems whose source is the filesystem"""

    def test_returns_none_when_the_filesystem_has_no_copy(self):
        module = _module()
        blade = _blade()
        assert get_copy_of(module, blade, _filesystem()) is None
        blade.get_file_systems.assert_called_once_with(filter=COPIES_OF_FS)
        module.fail_json.assert_not_called()

    @pytest.mark.parametrize("destroyed", [False, True])
    def test_returns_the_copy(self, destroyed):
        """A destroyed copy is listed until it is eradicated"""
        module = _module()
        other = _copy(name="fs-old", destroyed=destroyed)
        blade = _blade(copies=[other])
        assert get_copy_of(module, blade, _filesystem()) is other

    def test_passes_context(self):
        module = _module(context="member1")
        blade = _blade()
        get_copy_of(module, blade, _filesystem())
        blade.get_file_systems.assert_called_once_with(
            filter=COPIES_OF_FS, context_names=["member1"]
        )

    def test_fails_when_the_read_is_refused(self):
        module = _module(name="realm1::fs")
        blade = _blade()
        blade.get_file_systems.side_effect = None
        blade.get_file_systems.return_value = _response([], 403, REFUSED)
        with pytest.raises(FailJson):
            get_copy_of(module, blade, _filesystem(name="realm1::fs"))
        assert _fail_msg(module) == (
            "Failed to get the copies of filesystem realm1::fs. Error: " + REFUSED
        )

    def test_reads_nothing_for_a_filesystem_without_an_id(self):
        module = _module()
        blade = _blade(copies=[_copy(name="fs-old")])
        assert get_copy_of(module, blade, _filesystem(fs_id=None)) is None
        blade.get_file_systems.assert_not_called()


class TestIsCopyOf:
    """_is_copy_of recognises a copy by the ID of its source"""

    def test_same_id_is_a_copy(self):
        source = _filesystem(name="realm1::fs")
        target = _copy(name="realm1::fs-copy", of="realm1::fs")
        assert _is_copy_of(target, source, "realm1::fs") is True

    def test_same_id_is_a_copy_whatever_the_letter_case(self):
        """The array finds FS for the name fs and reports the stored name"""
        assert _is_copy_of(_copy(of="fs"), _filesystem(name="fs"), "FS") is True

    @pytest.mark.parametrize(
        "name, twin",
        [("realm1::fs", "fs"), ("fs", "realm1::fs"), ("realm2::fs", "realm1::fs")],
    )
    def test_copy_of_a_namesake_in_another_scope_is_not_a_copy(self, name, twin):
        """source.name is the bare name in every scope; the IDs differ"""
        source = _filesystem(name=name)
        target = _copy(of=twin, source_id=TWIN_ID)
        assert target.source.name == "fs"
        assert _is_copy_of(target, source, name) is False

    def test_filesystem_without_a_source_is_not_a_copy(self):
        target = _filesystem(name="fs-copy", fs_id=COPY_ID)
        assert _is_copy_of(target, _filesystem(), "fs") is False

    def test_filesystem_without_a_source_reference_is_not_a_copy(self):
        target = _filesystem(name="fs-copy", fs_id=COPY_ID)
        target.source = None
        assert _is_copy_of(target, _filesystem(), "fs") is False

    @pytest.mark.parametrize(
        "name, display_name, expected",
        [
            ("realm1::fs", "realm1::fs", True),
            ("REALM1::FS", "realm1::fs", True),
            ("realm1::fs", "fs", False),
            ("fs", "realm1::fs", False),
        ],
    )
    def test_full_name_decides_without_an_id(self, name, display_name, expected):
        target = _copy(of=display_name, source_id=None)
        assert _is_copy_of(target, _filesystem(name=name), name) is expected

    @pytest.mark.parametrize(
        "name, source_name, expected",
        [
            ("fs", "fs", True),
            ("realm1::fs", "fs", True),
            ("realm1::fs", "realm1::fs", True),
            ("realm1::FS", "fs", True),
            ("realm1::fs", "other", False),
        ],
    )
    def test_name_decides_without_id_and_full_name(self, name, source_name, expected):
        target = _copy(source_id=None)
        target.source.display_name = None
        target.source.name = source_name
        assert _is_copy_of(target, _filesystem(name=name), name) is expected


class TestCheckCopyScope:
    """_check_copy_scope keeps a copy in the realm of its source"""

    @pytest.mark.parametrize(
        "name, target_fs",
        [
            ("fs", "fs-copy"),
            ("realm1::fs", "realm1::fs-copy"),
            ("REALM1::fs", "realm1::fs-copy"),
        ],
    )
    def test_same_scope_passes(self, name, target_fs):
        module = _module(name=name, target_fs=target_fs)
        _check_copy_scope(module)
        module.fail_json.assert_not_called()

    @pytest.mark.parametrize("name", ["fs", "realm1::fs"])
    def test_target_in_the_spelling_of_the_source_is_left_alone(self, name):
        module = _module(name=name, target_fs=name + "-Copy")
        _check_copy_scope(module)
        assert module.params["target_fs"] == name + "-Copy"

    @pytest.mark.parametrize("target_fs", ["REALM1::FS-Copy", "Realm1::FS-Copy"])
    def test_target_takes_the_realm_as_the_source_has_it(self, target_fs):
        """The array reads the realm of a new filesystem as it is written"""
        module = _module(name="realm1::fs", target_fs=target_fs)
        _check_copy_scope(module)
        module.fail_json.assert_not_called()
        assert module.params["target_fs"] == "realm1::FS-Copy"

    @pytest.mark.parametrize(
        "name, target_fs, hint",
        [
            ("realm1::fs", "fs-copy", "in realm realm1, named realm1::<name>"),
            ("realm1::fs", "realm2::fs-copy", "in realm realm1, named realm1::<name>"),
            ("fs", "realm1::fs-copy", "outside of any realm"),
        ],
    )
    def test_other_scope_is_refused(self, name, target_fs, hint):
        module = _module(name=name, target_fs=target_fs)
        with pytest.raises(FailJson):
            _check_copy_scope(module)
        msg = _fail_msg(module)
        assert msg.startswith(
            "target_fs {0} must be in the same realm as the source "
            "filesystem {1}.".format(target_fs, name)
        )
        assert hint in msg


class TestPurefbSnapCopy:
    """state=copy through main()"""

    def test_copy_creates_target_from_named_snapshot(self):
        module = _module()
        blade = _blade(snapshots=[_snapshot()])
        run = _run_main(module, blade, _filesystem())
        run["reference"].assert_called_once_with(name="fs.snap")
        run["fs_post"].assert_called_once_with(source=run["reference"].return_value)
        blade.post_file_systems.assert_called_once_with(
            names=["fs-copy"],
            include_snapshot=True,
            file_system=run["fs_post"].return_value,
        )
        module.exit_json.assert_called_once_with(
            changed=True, promotion_status="promoting"
        )

    def test_copy_requires_target_fs(self):
        module = _module()
        blade = _blade(snapshots=[_snapshot()])
        run = _run_main(module, blade, _filesystem())
        required_if = run["ansible_module"].call_args.kwargs["required_if"]
        assert ["state", "copy", ["target_fs"]] in required_if

    def test_copy_unchanged_when_target_is_copy_of_source(self):
        module = _module()
        blade = _blade(snapshots=[_snapshot()], target=_copy())
        _run_main(module, blade, _filesystem())
        blade.post_file_systems.assert_not_called()
        module.exit_json.assert_called_once_with(
            changed=False, promotion_status="promoted"
        )

    def test_copy_unchanged_with_other_suffix_when_target_is_copy(self):
        """Idempotency keys on the copy's source filesystem, not the snapshot"""
        module = _module(suffix="other")
        blade = _blade(snapshots=[_snapshot(name="fs.other")], target=_copy())
        _run_main(module, blade, _filesystem())
        blade.post_file_systems.assert_not_called()
        module.exit_json.assert_called_once_with(
            changed=False, promotion_status="promoted"
        )

    @pytest.mark.parametrize(
        "name, target_fs, stored",
        [
            ("FS", "fs-copy", "fs"),
            ("realm1::FS", "realm1::fs-copy", "realm1::fs"),
            ("REALM1::fs", "Realm1::FS-COPY", "realm1::fs"),
        ],
    )
    def test_copy_unchanged_when_names_differ_in_letter_case(
        self, name, target_fs, stored
    ):
        """The array matches names whatever their case; the source ID decides"""
        module = _module(name=name, target_fs=target_fs)
        target = _copy(name=stored + "-copy", of=stored)
        blade = _blade(snapshots=[_snapshot(name=stored + ".snap")], target=target)
        _run_main(module, blade, _filesystem(name=stored))
        blade.post_file_systems.assert_not_called()
        module.exit_json.assert_called_once_with(
            changed=False, promotion_status="promoted"
        )

    def test_copy_fails_when_target_exists_with_other_source(self):
        module = _module()
        target = _filesystem(name="fs-copy", fs_id=COPY_ID)
        blade = _blade(snapshots=[_snapshot()], target=target)
        _run_main(module, blade, _filesystem(), expect=FailJson)
        blade.post_file_systems.assert_not_called()
        assert "is not a copy of fs" in _fail_msg(module)

    @pytest.mark.parametrize("name", ["fs", "realm1::fs"])
    def test_copy_fails_when_target_is_copy_of_a_namesake(self, name):
        """Same source name, another filesystem: the source ID differs"""
        realm = name.rpartition("::")[0]
        target_fs = realm + "::fs-copy" if realm else "fs-copy"
        module = _module(name=name, target_fs=target_fs)
        target = _copy(name=target_fs, of=name, source_id=TWIN_ID)
        blade = _blade(snapshots=[_snapshot(name=name + ".snap")], target=target)
        _run_main(module, blade, _filesystem(name=name), expect=FailJson)
        blade.post_file_systems.assert_not_called()
        assert _fail_msg(module).startswith(
            "Filesystem {0} already exists and is not a copy of {1}.".format(
                target_fs, name
            )
        )

    def test_copy_fails_when_target_is_destroyed(self):
        """A destroyed copy of the source can be recovered or eradicated"""
        module = _module()
        blade = _blade(snapshots=[_snapshot()], target=_copy(destroyed=True))
        _run_main(module, blade, _filesystem(), expect=FailJson)
        blade.post_file_systems.assert_not_called()
        assert "exists but is destroyed" in _fail_msg(module)
        assert "Recover or eradicate it before copying to it" in _fail_msg(module)

    def test_copy_fails_when_destroyed_target_is_not_a_copy(self):
        """A destroyed filesystem with another source must be eradicated"""
        module = _module()
        target = _filesystem(name="fs-copy", destroyed=True, fs_id=COPY_ID)
        blade = _blade(snapshots=[_snapshot()], target=target)
        _run_main(module, blade, _filesystem(), expect=FailJson)
        blade.post_file_systems.assert_not_called()
        msg = _fail_msg(module)
        assert "exists but is destroyed and is not a copy of fs" in msg
        assert "Eradicate it before copying to it" in msg
        assert "Recover" not in msg

    def test_copy_unchanged_for_a_copy_inside_a_realm(self):
        """The array reports the source of a realm copy by its bare name"""
        module = _module(name="realm1::fs", target_fs="realm1::fs-copy")
        target = _copy(name="realm1::fs-copy", of="realm1::fs")
        assert target.source.name == "fs"
        blade = _blade(snapshots=[_snapshot(name="realm1::fs.snap")], target=target)
        _run_main(module, blade, _filesystem(name="realm1::fs"))
        blade.post_file_systems.assert_not_called()
        module.exit_json.assert_called_once_with(
            changed=False, promotion_status="promoted"
        )

    def test_copy_fails_when_realm_target_has_other_source(self):
        module = _module(name="realm1::fs", target_fs="realm1::fs-copy")
        target = _copy(name="realm1::fs-copy", of="realm1::other", source_id=TWIN_ID)
        blade = _blade(snapshots=[_snapshot(name="realm1::fs.snap")], target=target)
        _run_main(module, blade, _filesystem(name="realm1::fs"), expect=FailJson)
        blade.post_file_systems.assert_not_called()
        assert "is not a copy of realm1::fs" in _fail_msg(module)

    @pytest.mark.parametrize(
        "name, target_fs, twin",
        [
            ("realm1::fs", "fs-copy", "fs"),
            ("fs", "realm1::fs-copy", "realm1::fs"),
            ("realm2::fs", "realm1::fs-copy", "realm1::fs"),
        ],
    )
    def test_copy_fails_for_existing_target_in_another_scope(
        self, name, target_fs, twin
    ):
        """An existing copy of a namesake in another scope is not accepted"""
        module = _module(name=name, target_fs=target_fs)
        target = _copy(name=target_fs, of=twin, source_id=TWIN_ID)
        blade = _blade(snapshots=[_snapshot(name=name + ".snap")], target=target)
        _run_main(module, blade, _filesystem(name=name), expect=FailJson)
        blade.post_file_systems.assert_not_called()
        assert "must be in the same realm as the source filesystem" in _fail_msg(module)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "name, target_fs",
        [
            ("realm1::fs", "fs-copy"),
            ("fs", "realm1::fs-copy"),
            ("realm2::fs", "realm1::fs-copy"),
        ],
    )
    def test_copy_to_another_scope_is_refused_in_both_modes(
        self, name, target_fs, check_mode
    ):
        """The array refuses it, so check mode does not report a change"""
        module = _module(name=name, target_fs=target_fs)
        module.check_mode = check_mode
        blade = _blade(snapshots=[_snapshot(name=name + ".snap")])
        _run_main(module, blade, _filesystem(name=name), expect=FailJson)
        blade.get_file_systems.assert_not_called()
        blade.post_file_systems.assert_not_called()
        module.exit_json.assert_not_called()
        assert _fail_msg(module).startswith(
            "target_fs {0} must be in the same realm as the source "
            "filesystem {1}.".format(target_fs, name)
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "name, target_fs",
        [
            ("REALM1::fs", "realm1::fs-copy"),
            ("realm1::fs", "REALM1::fs-copy"),
            ("Realm1::FS", "REALM1::fs-copy"),
        ],
    )
    def test_copy_inside_a_realm_whose_name_differs_in_case(
        self, name, target_fs, check_mode
    ):
        """One realm written in two ways is not another scope.

        The array refuses a new filesystem whose realm is not written as the
        realm of the source is stored, so the stored names are sent.
        """
        module = _module(name=name, target_fs=target_fs)
        module.check_mode = check_mode
        blade = _blade(snapshots=[_snapshot(name="realm1::fs.snap")])
        run = _run_main(module, blade, _filesystem(name="realm1::fs"))
        blade.get_file_system_snapshots.assert_called_once_with(
            names_or_owner_names=["realm1::fs.snap"]
        )
        assert blade.get_file_systems.call_args_list == [
            call(names=["realm1::fs-copy"]),
            call(filter=COPIES_OF_FS),
        ]
        if check_mode:
            blade.post_file_systems.assert_not_called()
            module.exit_json.assert_called_once_with(
                changed=True, promotion_status=None
            )
            return
        run["reference"].assert_called_once_with(name="realm1::fs.snap")
        blade.post_file_systems.assert_called_once_with(
            names=["realm1::fs-copy"],
            include_snapshot=True,
            file_system=run["fs_post"].return_value,
            default_exports=["''"],
        )
        module.exit_json.assert_called_once_with(
            changed=True, promotion_status="promoting"
        )

    def test_copy_fails_when_the_target_read_is_refused(self):
        """A refused read of the target is not taken to mean it is free"""
        module = _module()
        blade = _blade(snapshots=[_snapshot()])
        blade.get_file_systems.return_value = _response([], 403, REFUSED)
        _run_main(module, blade, _filesystem(), expect=FailJson)
        blade.post_file_systems.assert_not_called()
        assert _fail_msg(module) == (
            "Failed to get filesystem fs-copy. Error: " + REFUSED
        )

    def test_copy_check_mode_sends_nothing(self):
        module = _module()
        module.check_mode = True
        blade = _blade(snapshots=[_snapshot()])
        _run_main(module, blade, _filesystem())
        blade.post_file_systems.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True, promotion_status=None)

    def test_copy_fails_below_minimum_api_version(self):
        module = _module()
        blade = _blade(snapshots=[_snapshot()])
        _run_main(module, blade, _filesystem(), api_version="2.24", expect=FailJson)
        assert COPY_API_VERSION in _fail_msg(module)
        blade.get_file_systems.assert_not_called()
        blade.post_file_systems.assert_not_called()

    def test_copy_fails_when_snapshot_missing(self):
        module = _module()
        blade = _blade(snapshots=[])
        _run_main(module, blade, _filesystem(), expect=FailJson)
        assert "Snapshot fs.snap does not exist" in _fail_msg(module)
        blade.post_file_systems.assert_not_called()

    def test_copy_fails_when_snapshot_destroyed(self):
        module = _module()
        blade = _blade(snapshots=[_snapshot(destroyed=True)])
        _run_main(module, blade, _filesystem(), expect=FailJson)
        assert "Snapshot fs.snap is destroyed" in _fail_msg(module)
        blade.post_file_systems.assert_not_called()

    def test_copy_fails_when_source_filesystem_missing(self):
        module = _module()
        blade = _blade(snapshots=[_snapshot()])
        _run_main(module, blade, None, expect=FailJson)
        assert "Filesystem fs does not exist" in _fail_msg(module)
        blade.post_file_systems.assert_not_called()

    def test_copy_uses_latest_snapshot_without_suffix(self):
        module = _module(suffix=None)
        older = _snapshot(name="fs.older", created=1)
        newer = _snapshot(name="fs.newer", created=2)

        def snapshots(**kwargs):
            # The exact-name lookup for the generated suffix finds nothing;
            # the owner lookup returns every snapshot of the filesystem.
            if "." in kwargs["names_or_owner_names"][0]:
                return _response([], 400, SNAP_MISSING)
            return _response([older, newer])

        blade = _blade()
        blade.get_file_system_snapshots.side_effect = snapshots
        run = _run_main(module, blade, _filesystem())
        run["reference"].assert_called_once_with(name="fs.newer")
        blade.post_file_systems.assert_called_once()
        module.exit_json.assert_called_once_with(
            changed=True, promotion_status="promoting"
        )

    def test_copy_fails_without_any_snapshot(self):
        module = _module(suffix=None)
        blade = _blade(snapshots=[])
        blade.get_file_system_snapshots.return_value = _response([])
        _run_main(module, blade, _filesystem(), expect=FailJson)
        assert "has no snapshots to copy from" in _fail_msg(module)
        blade.post_file_systems.assert_not_called()

    def test_copy_fails_on_api_error(self):
        module = _module()
        blade = _blade(snapshots=[_snapshot()], post_status=400)
        _run_main(module, blade, _filesystem(), expect=FailJson)
        assert _fail_msg(module).startswith(
            "Failed to copy snapshot fs.snap to new filesystem fs-copy."
        )

    def test_copy_with_context_and_realm_target(self):
        module = _module(
            context="member1", name="realm1::fs", target_fs="realm1::fs-copy"
        )
        blade = _blade(snapshots=[_snapshot(name="realm1::fs.snap")])
        run = _run_main(module, blade, _filesystem(name="realm1::fs"))
        assert blade.get_file_systems.call_args_list == [
            call(names=["realm1::fs-copy"], context_names=["member1"]),
            call(filter=COPIES_OF_FS, context_names=["member1"]),
        ]
        blade.post_file_systems.assert_called_once_with(
            names=["realm1::fs-copy"],
            include_snapshot=True,
            file_system=run["fs_post"].return_value,
            context_names=["member1"],
            default_exports=["''"],
        )
        module.exit_json.assert_called_once_with(
            changed=True, promotion_status="promoting"
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_copy_reads_the_copies_of_the_source_before_it_creates_one(
        self, check_mode
    ):
        """The source has no copy, so the new one is created"""
        module = _module()
        module.check_mode = check_mode
        blade = _blade(snapshots=[_snapshot()])
        _run_main(module, blade, _filesystem())
        assert blade.get_file_systems.call_args_list == [
            call(names=["fs-copy"]),
            call(filter=COPIES_OF_FS),
        ]
        assert blade.post_file_systems.call_count == (0 if check_mode else 1)
        module.exit_json.assert_called_once_with(
            changed=True, promotion_status=None if check_mode else "promoting"
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "name, target_fs, other",
        [
            ("fs", "fs-copy", "fs-old"),
            ("realm1::fs", "realm1::fs-copy", "realm1::fs-old"),
        ],
    )
    def test_copy_fails_when_the_source_already_has_a_copy(
        self, name, target_fs, other, check_mode
    ):
        """The array creates one copy of a filesystem. Check mode does not
        report a change that the array then refuses"""
        module = _module(name=name, target_fs=target_fs)
        module.check_mode = check_mode
        blade = _blade(
            snapshots=[_snapshot(name=name + ".snap")],
            copies=[_copy(name=other, of=name)],
        )
        _run_main(module, blade, _filesystem(name=name), expect=FailJson)
        assert _fail_msg(module) == (
            "Filesystem {0} already has the copy {1} and the array allows one "
            "copy of a filesystem. Destroy and eradicate {1} before copying to "
            "{2}.".format(name, other, target_fs)
        )
        blade.post_file_systems.assert_not_called()
        module.exit_json.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_copy_fails_when_the_source_has_a_destroyed_copy(self, check_mode):
        """A destroyed copy counts until it is eradicated"""
        module = _module()
        module.check_mode = check_mode
        blade = _blade(
            snapshots=[_snapshot()], copies=[_copy(name="fs-old", destroyed=True)]
        )
        _run_main(module, blade, _filesystem(), expect=FailJson)
        assert _fail_msg(module) == (
            "Filesystem fs already has the copy fs-old, which is destroyed but "
            "not eradicated, and the array allows one copy of a filesystem. "
            "Eradicate fs-old before copying to fs-copy."
        )
        blade.post_file_systems.assert_not_called()
        module.exit_json.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_copy_names_the_source_as_the_array_has_it(self, check_mode):
        """The array finds FS for the name fs; its ID finds the copies"""
        module = _module(name="FS")
        module.check_mode = check_mode
        blade = _blade(snapshots=[_snapshot()])
        blade.get_file_systems.side_effect = [
            _response([_filesystem()]),
            _response([], 400, FS_MISSING),
            _response([_copy(name="fs-old")]),
        ]
        _run_main(module, blade, None, expect=FailJson, real_read=True)
        assert blade.get_file_systems.call_args_list == [
            call(names=["FS"]),
            call(names=["fs-copy"]),
            call(filter=COPIES_OF_FS),
        ]
        assert _fail_msg(module).startswith(
            "Filesystem fs already has the copy fs-old and the array allows"
        )
        blade.post_file_systems.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_copy_fails_when_the_read_of_the_copies_is_refused(self, check_mode):
        """A refused read is not taken to mean the source has no copy"""
        module = _module()
        module.check_mode = check_mode
        blade = _blade(snapshots=[_snapshot()])
        blade.get_file_systems.side_effect = [
            _response([], 400, FS_MISSING),
            _response([], 403, REFUSED),
        ]
        _run_main(module, blade, _filesystem(), expect=FailJson)
        assert _fail_msg(module) == (
            "Failed to get the copies of filesystem fs. Error: " + REFUSED
        )
        blade.post_file_systems.assert_not_called()
        module.exit_json.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_copy_to_the_existing_copy_does_not_read_the_copies(self, check_mode):
        """The copy the source has is the target: nothing to create"""
        module = _module()
        module.check_mode = check_mode
        blade = _blade(snapshots=[_snapshot()], target=_copy(), copies=[_copy()])
        _run_main(module, blade, _filesystem())
        blade.get_file_systems.assert_called_once_with(names=["fs-copy"])
        blade.post_file_systems.assert_not_called()
        module.exit_json.assert_called_once_with(
            changed=False, promotion_status="promoted"
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_copy_to_an_existing_filesystem_is_still_refused_for_the_target(
        self, check_mode
    ):
        """An existing target that is not a copy is reported as before,
        whether or not the source has a copy elsewhere"""
        module = _module()
        module.check_mode = check_mode
        blade = _blade(
            snapshots=[_snapshot()],
            target=_filesystem(name="fs-copy", fs_id=COPY_ID),
            copies=[_copy(name="fs-old")],
        )
        _run_main(module, blade, _filesystem(), expect=FailJson)
        assert _fail_msg(module) == (
            "Filesystem fs-copy already exists and is not a copy of fs. "
            "Existing filesystems are not overwritten."
        )
        blade.get_file_systems.assert_called_once_with(names=["fs-copy"])

    @pytest.mark.parametrize(
        "kwargs, message",
        [
            (
                {"suffix": "none"},
                "Snapshot fs.none does not exist, cannot copy from it.",
            ),
            (
                {"target_fs": "realm1::fs-copy"},
                "target_fs realm1::fs-copy must be in the same realm as the "
                "source filesystem fs.",
            ),
        ],
    )
    def test_copy_refusals_of_the_task_come_before_the_copies_are_read(
        self, kwargs, message
    ):
        module = _module(**kwargs)
        blade = _blade(copies=[_copy(name="fs-old")])
        _run_main(module, blade, _filesystem(), expect=FailJson)
        assert _fail_msg(module).startswith(message)
        blade.get_file_systems.assert_not_called()


class TestPurefbSnapMissingFilesystem:
    """A filesystem that does not exist, or that the identity cannot see"""

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["fs", "norealm::fs", "realm2::fs"])
    def test_present_fails(self, name, check_mode):
        module = _module(name=name, state="present", target_fs=None)
        module.check_mode = check_mode
        blade = _blade()
        _run_main(module, blade, None, expect=FailJson)
        assert _fail_msg(module) == (
            "Filesystem {0} does not exist, cannot create a snapshot of "
            "it.".format(name)
        )
        blade.post_file_system_snapshots.assert_not_called()
        module.exit_json.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("suffix", [None, "snap"])
    def test_restore_fails(self, suffix, check_mode):
        module = _module(state="restore", suffix=suffix, target_fs=None)
        module.check_mode = check_mode
        blade = _blade()
        _run_main(module, blade, None, expect=FailJson)
        assert _fail_msg(module) == "Filesystem fs does not exist, cannot restore it."
        blade.post_file_systems.assert_not_called()
        module.exit_json.assert_not_called()

    @pytest.mark.parametrize("eradicate", [True, False])
    def test_absent_is_unchanged(self, eradicate):
        module = _module(state="absent", eradicate=eradicate, target_fs=None)
        blade = _blade()
        _run_main(module, blade, None)
        blade.patch_file_system_snapshots.assert_not_called()
        blade.delete_file_system_snapshots.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_present_fails_when_array_says_filesystem_does_not_exist(self):
        """main() reads the filesystem itself: the array answers 400"""
        module = _module(state="present", target_fs=None)
        blade = _blade()
        _run_main(module, blade, None, expect=FailJson, real_read=True)
        blade.get_file_systems.assert_called_once_with(names=["fs"])
        assert "Filesystem fs does not exist" in _fail_msg(module)
        blade.post_file_system_snapshots.assert_not_called()

    def test_present_fails_for_a_bare_name_of_a_realm_scoped_administrator(self):
        """That identity gets an empty listing for a name outside its realm"""
        module = _module(state="present", target_fs=None)
        blade = _blade()
        blade.get_file_systems.return_value = _response([])
        blade.get_file_system_snapshots.return_value = _response([], 400, FS_MISSING)
        _run_main(module, blade, None, expect=FailJson, real_read=True)
        assert "Filesystem fs does not exist" in _fail_msg(module)
        blade.post_file_system_snapshots.assert_not_called()

    @pytest.mark.parametrize("destroyed", [False, True])
    def test_absent_does_not_read_the_filesystem(self, destroyed):
        """state=absent acts on the snapshot alone"""
        module = _module(state="absent", eradicate=True, target_fs=None)
        blade = _blade(snapshots=[_snapshot(destroyed=destroyed)])
        blade.get_file_systems.return_value = _response([], 403, REFUSED)
        blade.patch_file_system_snapshots.return_value = _response([])
        blade.delete_file_system_snapshots.return_value = _response([])
        _run_main(module, blade, None, real_read=True)
        blade.get_file_systems.assert_not_called()
        blade.delete_file_system_snapshots.assert_called_once_with(names=["fs.snap"])
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("state", ["present", "restore", "copy"])
    def test_refused_filesystem_read_fails_with_array_message(self, state):
        """A refused read is neither absent nor a reason to report no change"""
        module = _module(state=state)
        blade = _blade(snapshots=[_snapshot()])
        blade.get_file_systems.return_value = _response([], 403, REFUSED)
        _run_main(module, blade, None, expect=FailJson, real_read=True)
        assert _fail_msg(module) == "Failed to get filesystem fs. Error: " + REFUSED
        module.exit_json.assert_not_called()

    @pytest.mark.parametrize("state", ["present", "absent", "restore", "copy"])
    def test_refused_snapshot_read_fails_with_array_message(self, state):
        module = _module(state=state)
        blade = _blade()
        blade.get_file_system_snapshots.return_value = _response([], 403, REFUSED)
        _run_main(module, blade, _filesystem(), expect=FailJson)
        assert _fail_msg(module) == "Failed to get snapshot fs.snap. Error: " + REFUSED
        blade.post_file_system_snapshots.assert_not_called()
        blade.patch_file_system_snapshots.assert_not_called()
        module.exit_json.assert_not_called()


DESTROYED = (
    "Filesystem {0} is destroyed. A snapshot cannot be created or changed "
    "until the filesystem is recovered."
)


class TestPurefbSnapDestroyedFilesystem:
    """A destroyed filesystem: the array destroys its snapshots with it"""

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["fs1", "realm1::fs1"])
    @pytest.mark.parametrize("has_snapshot", [True, False])
    def test_present_fails(self, has_snapshot, name, check_mode):
        """Neither a new suffix nor the suffix of a destroyed snapshot is ok"""
        module = _module(name=name, state="present", target_fs=None)
        module.check_mode = check_mode
        snapshots = [_snapshot(name + ".snap", destroyed=True)] if has_snapshot else []
        blade = _blade(snapshots=snapshots)
        _run_main(
            module, blade, _filesystem(name=name, destroyed=True), expect=FailJson
        )
        assert _fail_msg(module) == DESTROYED.format(name)
        blade.post_file_system_snapshots.assert_not_called()
        blade.patch_file_system_snapshots.assert_not_called()
        module.exit_json.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_present_without_a_suffix_fails(self, check_mode):
        module = _module(name="fs1", state="present", suffix=None, target_fs=None)
        module.check_mode = check_mode
        blade = _blade()
        _run_main(
            module, blade, _filesystem(name="fs1", destroyed=True), expect=FailJson
        )
        assert _fail_msg(module) == DESTROYED.format("fs1")
        blade.post_file_system_snapshots.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "name, stored",
        [
            ("fs1", "fs1"),
            ("FS1", "fs1"),
            ("realm1::fs1", "realm1::fs1"),
            ("REALM1::Fs1", "realm1::fs1"),
        ],
    )
    def test_present_is_decided_from_the_read_of_the_filesystem(
        self, name, stored, check_mode
    ):
        """main() reads the filesystem itself; nothing else is read or sent"""
        module = _module(name=name, state="present", target_fs=None)
        module.check_mode = check_mode
        blade = _blade(target=_filesystem(name=stored, destroyed=True))
        _run_main(module, blade, None, expect=FailJson, real_read=True)
        blade.get_file_systems.assert_called_once_with(names=[name])
        assert _fail_msg(module) == DESTROYED.format(stored)
        blade.get_file_system_snapshots.assert_not_called()
        blade.post_file_system_snapshots.assert_not_called()
        blade.patch_file_system_snapshots.assert_not_called()
        module.exit_json.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_present_with_a_target_fails_before_the_connections_are_read(
        self, check_mode
    ):
        module = _module(
            name="fs1", state="present", now=True, target="remote1", target_fs=None
        )
        module.check_mode = check_mode
        blade = _blade()
        _run_main(
            module, blade, _filesystem(name="fs1", destroyed=True), expect=FailJson
        )
        assert _fail_msg(module) == DESTROYED.format("fs1")
        blade.get_array_connections.assert_not_called()
        blade.post_file_system_snapshots.assert_not_called()

    @pytest.mark.parametrize("name", ["fs1", "realm1::fs1"])
    def test_present_on_a_recovered_filesystem_is_unchanged(self, name):
        """The array recovers the snapshots it destroyed with the filesystem"""
        module = _module(name=name, state="present", target_fs=None)
        blade = _blade(snapshots=[_snapshot(name + ".snap")])
        _run_main(module, blade, _filesystem(name=name))
        blade.patch_file_system_snapshots.assert_not_called()
        blade.post_file_system_snapshots.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["fs1", "realm1::fs1"])
    def test_present_recovers_a_destroyed_snapshot_of_a_live_filesystem(
        self, name, check_mode
    ):
        module = _module(name=name, state="present", target_fs=None)
        module.check_mode = check_mode
        blade = _blade(snapshots=[_snapshot(name + ".snap", destroyed=True)])
        blade.patch_file_system_snapshots.return_value = _response([])
        _run_main(module, blade, _filesystem(name=name))
        if check_mode:
            blade.patch_file_system_snapshots.assert_not_called()
        else:
            blade.patch_file_system_snapshots.assert_called_once()
            assert blade.patch_file_system_snapshots.call_args.kwargs["names"] == [
                name + ".snap"
            ]
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["fs1", "realm1::fs1"])
    @pytest.mark.parametrize(
        "state, suffix, message",
        [
            ("restore", "snap", "Snapshot {0}.snap is destroyed. Recover it before"),
            ("restore", None, "Latest snapshot {0}.snap is destroyed."),
            ("copy", "snap", "Snapshot {0}.snap is destroyed. Recover it before"),
            ("copy", None, "Latest snapshot {0}.snap is destroyed."),
        ],
    )
    def test_restore_and_copy_fail_on_the_destroyed_snapshot(
        self, state, suffix, message, name, check_mode
    ):
        """These states keep reporting the snapshot, which is destroyed too"""
        target_fs = "realm1::fs1-copy" if "::" in name else "fs1-copy"
        module = _module(name=name, state=state, suffix=suffix, target_fs=target_fs)
        module.check_mode = check_mode
        blade = _blade(snapshots=[_snapshot(name + ".snap", destroyed=True)])
        _run_main(
            module, blade, _filesystem(name=name, destroyed=True), expect=FailJson
        )
        assert _fail_msg(module).startswith(message.format(name))
        blade.post_file_systems.assert_not_called()
        module.exit_json.assert_not_called()

    @pytest.mark.parametrize(
        "state, message",
        [
            ("restore", "Filesystem fs1 has no snapshots to restore from."),
            ("copy", "Filesystem fs1 has no snapshots to copy from."),
        ],
    )
    def test_restore_and_copy_fail_without_any_snapshot(self, state, message):
        module = _module(name="fs1", state=state, suffix=None, target_fs="fs1-copy")
        blade = _blade()
        # The generated suffix names no snapshot; the filesystem owns none
        blade.get_file_system_snapshots.side_effect = [
            _response([], 400, SNAP_MISSING),
            _response([]),
        ]
        _run_main(
            module, blade, _filesystem(name="fs1", destroyed=True), expect=FailJson
        )
        assert _fail_msg(module) == message
        blade.post_file_systems.assert_not_called()

    @pytest.mark.parametrize("name", ["fs1", "realm1::fs1"])
    @pytest.mark.parametrize("eradicate", [True, False])
    def test_absent_acts_on_the_snapshot_alone(self, eradicate, name):
        """The destroyed snapshot is left alone, or eradicated when asked"""
        module = _module(name=name, state="absent", eradicate=eradicate, target_fs=None)
        blade = _blade(
            snapshots=[_snapshot(name + ".snap", destroyed=True)],
            target=_filesystem(name=name, destroyed=True),
        )
        blade.delete_file_system_snapshots.return_value = _response([])
        _run_main(module, blade, None, real_read=True)
        blade.get_file_systems.assert_not_called()
        blade.patch_file_system_snapshots.assert_not_called()
        if eradicate:
            blade.delete_file_system_snapshots.assert_called_once_with(
                names=[name + ".snap"]
            )
        else:
            blade.delete_file_system_snapshots.assert_not_called()
        module.exit_json.assert_called_once_with(changed=eradicate)


class TestPurefbSnapCreate:
    """state=present for a snapshot that does not exist yet"""

    @pytest.mark.parametrize("name", ["fs", "realm1::fs"])
    def test_create_without_target_does_not_read_array_connections(self, name):
        module = _module(name=name, state="present", target_fs=None)
        blade = _blade()
        run = _run_main(module, blade, _filesystem(name=name))
        blade.get_array_connections.assert_not_called()
        run["snap_post"].assert_called_once_with(suffix="snap")
        blade.post_file_system_snapshots.assert_called_once_with(
            source_names=[name], file_system_snapshot=run["snap_post"].return_value
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_create_check_mode_sends_nothing(self):
        module = _module(state="present", target_fs=None)
        module.check_mode = True
        blade = _blade()
        _run_main(module, blade, _filesystem())
        blade.get_array_connections.assert_not_called()
        blade.post_file_system_snapshots.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    def test_create_with_connected_target(self):
        module = _module(state="present", target_fs=None, now=True, target="remote1")
        blade = _blade()
        run = _run_main(module, blade, _filesystem())
        blade.get_array_connections.assert_called_once_with()
        blade.post_file_system_snapshots.assert_called_once_with(
            source_names=["fs"],
            send=True,
            targets=["remote1"],
            file_system_snapshot=run["snap_post"].return_value,
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_create_with_target_and_context(self):
        module = _module(
            state="present", target_fs=None, now=True, target="remote1", context="m1"
        )
        blade = _blade()
        _run_main(module, blade, _filesystem())
        blade.get_array_connections.assert_called_once_with(context_names=["m1"])
        blade.post_file_system_snapshots.assert_called_once()
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize(
        "connections",
        [
            [],
            [_connection(name="other")],
            [_connection(status="connecting")],
        ],
    )
    def test_create_fails_when_target_is_not_connected(self, connections):
        module = _module(state="present", target_fs=None, now=True, target="remote1")
        blade = _blade()
        blade.get_array_connections.return_value = _response(connections)
        _run_main(module, blade, _filesystem(), expect=FailJson)
        assert _fail_msg(module) == (
            "Selected target is not a correctly connected system"
        )
        blade.post_file_system_snapshots.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_create_fails_when_array_connections_read_is_refused(self, check_mode):
        module = _module(state="present", target_fs=None, now=True, target="remote1")
        module.check_mode = check_mode
        blade = _blade()
        blade.get_array_connections.return_value = _response([], 403, REFUSED)
        _run_main(module, blade, _filesystem(), expect=FailJson)
        assert _fail_msg(module) == (
            "Failed to get the array connections to check target remote1. "
            "Error: " + REFUSED
        )
        blade.post_file_system_snapshots.assert_not_called()


RETENTION_OFF = "Snapshot retention edit is not enabled on this cluster."
SDK_TOO_OLD = (
    "The installed py-pure-client does not send keep_for. "
    "py-pure-client 1.100.0 or higher is required."
)


class TestPurefbSnapKeepFor:
    """keep_for is sent when the task creates the snapshot, from REST 2.31"""

    @pytest.mark.parametrize("name", ["fs", "realm1::fs"])
    def test_create_sends_keep_for_in_milliseconds(self, name):
        module = _module(name=name, state="present", target_fs=None, keep_for=3600)
        blade = _blade()
        run = _run_main(module, blade, _filesystem(name=name), api_version="2.31")
        run["snap_post"].assert_called_once_with(suffix="snap", keep_for=3600000)
        blade.post_file_system_snapshots.assert_called_once_with(
            source_names=[name], file_system_snapshot=run["snap_post"].return_value
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_create_with_target_sends_keep_for(self):
        module = _module(
            state="present", target_fs=None, now=True, target="remote1", keep_for=60
        )
        blade = _blade()
        run = _run_main(module, blade, _filesystem(), api_version="2.31")
        run["snap_post"].assert_called_once_with(suffix="snap", keep_for=60000)
        blade.post_file_system_snapshots.assert_called_once_with(
            source_names=["fs"],
            send=True,
            targets=["remote1"],
            file_system_snapshot=run["snap_post"].return_value,
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_create_with_context_sends_keep_for(self):
        module = _module(state="present", target_fs=None, context="m1", keep_for=60)
        blade = _blade()
        run = _run_main(module, blade, _filesystem(), api_version="2.31")
        run["snap_post"].assert_called_once_with(suffix="snap", keep_for=60000)
        blade.post_file_system_snapshots.assert_called_once_with(
            source_names=["fs"],
            file_system_snapshot=run["snap_post"].return_value,
            context_names=["m1"],
        )

    def test_create_without_keep_for_sends_the_suffix_alone(self):
        module = _module(state="present", target_fs=None)
        blade = _blade()
        run = _run_main(module, blade, _filesystem(), api_version="2.31")
        run["snap_post"].assert_called_once_with(suffix="snap")

    def test_create_check_mode_sends_nothing(self):
        module = _module(state="present", target_fs=None, keep_for=3600)
        module.check_mode = True
        blade = _blade()
        run = _run_main(module, blade, _filesystem(), api_version="2.31")
        run["snap_post"].assert_not_called()
        blade.post_file_system_snapshots.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("snapshots", [None, [_snapshot()]])
    @pytest.mark.parametrize("api_version", ["2.17", "2.30"])
    def test_needs_rest_2_31(self, api_version, snapshots, check_mode):
        module = _module(state="present", target_fs=None, keep_for=3600)
        module.check_mode = check_mode
        blade = _blade(snapshots=snapshots)
        _run_main(
            module, blade, _filesystem(), api_version=api_version, expect=FailJson
        )
        assert _fail_msg(module) == "Minimum FlashBlade REST version for keep_for: 2.31"
        # Decided from the version alone: nothing is read or sent
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("snapshots", [None, [_snapshot()]])
    def test_needs_an_sdk_that_sends_keep_for(self, snapshots, check_mode):
        """An SDK that leaves keep_for out would create a snapshot without it"""
        module = _module(state="present", target_fs=None, keep_for=3600)
        module.check_mode = check_mode
        blade = _blade(snapshots=snapshots)
        run = _run_main(
            module,
            blade,
            _filesystem(),
            api_version="2.31",
            sdk_keep_for=False,
            expect=FailJson,
        )
        assert _fail_msg(module) == SDK_TOO_OLD
        assert blade.mock_calls == []
        run["snap_post"].assert_not_called()

    def test_rest_version_is_reported_before_the_sdk(self):
        module = _module(state="present", target_fs=None, keep_for=3600)
        blade = _blade()
        _run_main(
            module,
            blade,
            _filesystem(),
            api_version="2.30",
            sdk_keep_for=False,
            expect=FailJson,
        )
        assert _fail_msg(module) == "Minimum FlashBlade REST version for keep_for: 2.31"

    def test_sdk_is_not_checked_without_keep_for(self):
        module = _module(state="present", target_fs=None)
        blade = _blade()
        run = _run_main(
            module, blade, _filesystem(), api_version="2.31", sdk_keep_for=False
        )
        run["snap_post"].assert_called_once_with(suffix="snap")
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("api_version", ["2.30", "2.31"])
    @pytest.mark.parametrize("state", ["absent", "restore", "copy"])
    def test_another_state_does_not_use_keep_for(self, state, api_version):
        """keep_for is neither sent nor checked when no snapshot is created"""
        module = _module(state=state, keep_for=3600)
        blade = _blade(snapshots=[_snapshot()])
        blade.patch_file_system_snapshots.return_value = _response([])
        run = _run_main(
            module, blade, _filesystem(), api_version=api_version, sdk_keep_for=False
        )
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args.kwargs["changed"] is True
        run["snap_post"].assert_not_called()
        blade.post_file_system_snapshots.assert_not_called()
        if state == "absent":
            blade.patch_file_system_snapshots.assert_called_once()
            blade.post_file_systems.assert_not_called()
        else:
            blade.post_file_systems.assert_called_once()
            blade.patch_file_system_snapshots.assert_not_called()

    def test_version_is_not_checked_for_another_state(self):
        module = _module(state="absent", target_fs=None, keep_for=3600)
        blade = _blade()
        _run_main(module, blade, None, api_version="2.30")
        module.exit_json.assert_called_once_with(changed=False)

    @pytest.mark.parametrize("state", ["present", "restore", "copy"])
    @pytest.mark.parametrize("keep_for", [0, -1])
    def test_must_be_greater_than_zero(self, keep_for, state):
        module = _module(state=state, keep_for=keep_for)
        blade = _blade()
        _run_main(module, blade, _filesystem(), api_version="2.31", expect=FailJson)
        assert _fail_msg(module) == (
            "keep_for must be a number of seconds greater than 0, "
            "not {0}.".format(keep_for)
        )
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("exists", [True, False])
    @pytest.mark.parametrize("keep_for", [0, -1])
    def test_absent_does_not_look_at_keep_for(self, keep_for, exists, check_mode):
        """A removal creates no snapshot, so the value decides nothing"""
        module = _module(state="absent", target_fs=None, keep_for=keep_for)
        module.check_mode = check_mode
        blade = _blade(snapshots=[_snapshot()] if exists else None)
        blade.patch_file_system_snapshots.return_value = _response([])
        _run_main(module, blade, None, api_version="2.30")
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=exists)
        assert blade.patch_file_system_snapshots.called is (exists and not check_mode)

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_existing_snapshot_is_left_as_it_is(self, check_mode):
        module = _module(state="present", target_fs=None, keep_for=3600)
        module.check_mode = check_mode
        blade = _blade(snapshots=[_snapshot()])
        _run_main(module, blade, _filesystem(), api_version="2.31")
        blade.post_file_system_snapshots.assert_not_called()
        blade.patch_file_system_snapshots.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_destroyed_snapshot_is_recovered_without_keep_for(self):
        module = _module(state="present", target_fs=None, keep_for=3600)
        blade = _blade(snapshots=[_snapshot(destroyed=True)])
        blade.patch_file_system_snapshots.return_value = _response([])
        with patch(MODULE + ".FileSystemSnapshot") as snapshot:
            _run_main(module, blade, _filesystem(), api_version="2.31")
        snapshot.assert_called_once_with(destroyed=False)
        blade.patch_file_system_snapshots.assert_called_once_with(
            names=["fs.snap"], file_system_snapshot=snapshot.return_value
        )
        blade.post_file_system_snapshots.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    def test_refusal_of_the_array_is_reported(self):
        module = _module(state="present", target_fs=None, keep_for=3600)
        blade = _blade()
        blade.post_file_system_snapshots.return_value = _response(
            [], 400, RETENTION_OFF
        )
        _run_main(module, blade, _filesystem(), api_version="2.31", expect=FailJson)
        assert _fail_msg(module) == (
            "Failed to create remote snapshot. Error: " + RETENTION_OFF
        )


class _PostWithKeepFor:
    """FileSystemSnapshotPost of a py-pure-client release that has keep_for"""

    def __init__(self, suffix=None, keep_for=None):
        self.suffix = suffix
        self.keep_for = keep_for


class _PostWithoutKeepFor:
    """FileSystemSnapshotPost of a py-pure-client release without keep_for.

    The model takes a field it does not know without an error and leaves it
    out; reading the field then raises AttributeError.
    """

    def __init__(self, suffix=None, **_unknown):
        self.suffix = suffix


class TestSdkSendsKeepFor:
    """_sdk_sends_keep_for tells whether the installed SDK sends keep_for"""

    def test_model_with_keep_for(self):
        with patch(MODULE + ".FileSystemSnapshotPost", _PostWithKeepFor):
            assert _sdk_sends_keep_for() is True

    def test_model_that_leaves_keep_for_out(self):
        with patch(MODULE + ".FileSystemSnapshotPost", _PostWithoutKeepFor):
            assert _sdk_sends_keep_for() is False

    def test_model_that_refuses_keep_for(self):
        with patch(MODULE + ".FileSystemSnapshotPost", side_effect=TypeError):
            assert _sdk_sends_keep_for() is False


class TestCheckNames:
    """_check_names takes each name as the name of one object"""

    @pytest.mark.parametrize(
        "option, value",
        [
            ("name", "f*"),
            ("name", "*::fs"),
            ("name", "fs,realm1::fs"),
            ("suffix", "*"),
            ("suffix", "snap,realm1::fs.snap"),
            ("target_fs", "fs-c*"),
            ("target_fs", "fs-copy,fs-copy2"),
        ],
    )
    def test_pattern_or_list_is_refused(self, option, value):
        module = _module(**{option: value})
        with pytest.raises(FailJson):
            _check_names(module)
        assert _fail_msg(module).startswith(
            "{0} {1} is not the name of one filesystem or snapshot".format(
                option, value
            )
        )

    def test_blanks_around_a_name_are_removed(self):
        """The array ignores them; the suffix is left as it was given"""
        module = _module(name=" realm1::fs ", suffix=" snap ", target_fs=" fs-copy ")
        _check_names(module)
        module.fail_json.assert_not_called()
        assert module.params["name"] == "realm1::fs"
        assert module.params["target_fs"] == "fs-copy"
        assert module.params["suffix"] == " snap "

    def test_names_that_were_not_given_are_left_alone(self):
        module = _module(suffix=None, target_fs=None)
        _check_names(module)
        module.fail_json.assert_not_called()
        assert module.params["suffix"] is None
        assert module.params["target_fs"] is None


class TestPurefbSnapNames:
    """main() acts on the one filesystem and snapshot that have the names"""

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "state, option, value",
        [
            ("present", "name", "f*"),
            ("present", "name", "fs,fs2"),
            ("present", "name", "*::fs"),
            ("present", "suffix", "*"),
            ("present", "suffix", "snap,realm1::fs.snap"),
            ("restore", "name", "f*"),
            ("copy", "name", "f*"),
            ("copy", "target_fs", "fs-c*"),
        ],
    )
    def test_pattern_or_list_is_refused_before_anything_is_read(
        self, state, option, value, check_mode
    ):
        """The array answers such a look-up with objects of other names"""
        module = _module(state=state, eradicate=True, **{option: value})
        module.check_mode = check_mode
        blade = _blade(snapshots=[_snapshot()], target=_copy())
        _run_main(module, blade, _filesystem(), expect=FailJson, real_read=True)
        assert blade.mock_calls == []
        module.exit_json.assert_not_called()
        module.warn.assert_not_called()
        assert _fail_msg(module).startswith(
            "{0} {1} is not the name of one filesystem or snapshot".format(
                option, value
            )
        )

    def test_absent_with_blanks_around_the_name_finds_the_snapshot(self):
        """Blanks inside the name of the snapshot would hide it"""
        module = _module(name=" fs ", state="absent", target_fs=None)
        blade = _blade(snapshots=[_snapshot()])
        blade.patch_file_system_snapshots.return_value = _response([])
        _run_main(module, blade, None)
        blade.get_file_system_snapshots.assert_called_once_with(
            names_or_owner_names=["fs.snap"]
        )
        blade.patch_file_system_snapshots.assert_called_once()
        assert blade.patch_file_system_snapshots.call_args.kwargs["names"] == [
            "fs.snap"
        ]
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize(
        "name, stored", [("FS", "fs"), ("REALM1::fs", "realm1::fs"), (" fs ", "fs")]
    )
    def test_create_uses_the_name_the_array_has(self, name, stored):
        module = _module(name=name, state="present", target_fs=None)
        blade = _blade()
        run = _run_main(module, blade, _filesystem(name=stored))
        blade.get_file_system_snapshots.assert_called_once_with(
            names_or_owner_names=[stored + ".snap"]
        )
        blade.post_file_system_snapshots.assert_called_once_with(
            source_names=[stored], file_system_snapshot=run["snap_post"].return_value
        )
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize(
        "name, stored", [("FS", "fs"), ("REALM1::fs", "realm1::fs")]
    )
    def test_restore_from_the_latest_snapshot_uses_the_name_the_array_has(
        self, name, stored
    ):
        """The array refuses a restore whose target is not written as the
        filesystem of the source snapshot is"""
        module = _module(name=name, state="restore", suffix=None, target_fs=None)
        older = _snapshot(name=stored + ".older", created=1)
        newer = _snapshot(name=stored + ".newer", created=2)

        def snapshots(**kwargs):
            if "." in kwargs["names_or_owner_names"][0]:
                return _response([], 400, SNAP_MISSING)
            assert kwargs["names_or_owner_names"] == [stored]
            return _response([older, newer])

        blade = _blade()
        blade.get_file_system_snapshots.side_effect = snapshots
        run = _run_main(module, blade, _filesystem(name=stored))
        run["reference"].assert_called_once_with(name=stored + ".newer")
        blade.post_file_systems.assert_called_once_with(
            names=[stored],
            overwrite=True,
            discard_non_snapshotted_data=True,
            file_system=run["fs_post"].return_value,
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_restore_from_a_suffix_uses_the_name_the_array_has(self):
        module = _module(name="REALM1::FS", state="restore", target_fs=None)
        blade = _blade(snapshots=[_snapshot(name="realm1::fs.snap")])
        run = _run_main(module, blade, _filesystem(name="realm1::fs"))
        run["reference"].assert_called_once_with(name="realm1::fs.snap")
        blade.post_file_systems.assert_called_once_with(
            names=["realm1::fs"],
            overwrite=True,
            discard_non_snapshotted_data=True,
            file_system=run["fs_post"].return_value,
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_missing_filesystem_is_reported_by_the_name_given(self):
        module = _module(name="REALM1::FS", state="restore", target_fs=None)
        blade = _blade()
        _run_main(module, blade, None, expect=FailJson)
        assert _fail_msg(module) == (
            "Filesystem REALM1::FS does not exist, cannot restore it."
        )


class TestPurefbSnapAbsent:
    """state=absent reports ok for what is not there and removes nothing that
    the task does not name"""

    @staticmethod
    def _blade():
        """An array with fs.snap, fs.snap2 and a snapshot of another filesystem"""
        blade = _blade()
        _as_the_array_reads(
            blade, _snapshot("fs.snap"), _snapshot("fs.snap2"), _snapshot("fs2.snap")
        )
        blade.patch_file_system_snapshots.return_value = _response([])
        blade.delete_file_system_snapshots.return_value = _response([])
        return blade

    def test_module_runs_with_the_name_helpers_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        for helper in (
            "absent_unless_one_object_name",
            "drop_unless_one_object_name",
            "one_object_name",
            "same_object_name",
        ):
            assert getattr(sys.modules[MODULE], helper) is getattr(real_common, helper)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("eradicate", [True, False])
    @pytest.mark.parametrize(
        "option, value",
        [
            ("name", "fs,fs2"),
            ("name", "fs,"),
            ("name", ",fs"),
            ("name", "f*"),
            ("name", "fs*"),
            ("name", "*"),
            ("name", ""),
            ("name", "  "),
            ("name", "fs\nfs2"),
            ("suffix", "snap,snap2"),
            ("suffix", "snap,"),
            ("suffix", "sna*"),
            ("suffix", "snap2*"),
            ("suffix", "*"),
            ("suffix", ""),
            ("suffix", "  "),
            ("suffix", "snap,realm1::fs.snap"),
        ],
    )
    def test_name_of_no_snapshot_ends_the_removal_unchanged(
        self, option, value, eradicate, check_mode
    ):
        """Also a pattern or a list that the array answers with one snapshot"""
        params = {"name": "fs", "suffix": "snap", option: value}
        module = _module(state="absent", eradicate=eradicate, target_fs=None, **params)
        module.check_mode = check_mode
        blade = self._blade()
        run = _run_main(module, blade, None, real_read=True)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once()
        warning = module.warn.call_args[0][0]
        assert warning.startswith(
            "{0} {1!r} is not the name of one object".format(option, value)
        )
        assert warning.endswith("Nothing was removed.")
        run["get_system"].assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize(
        "name, shown",
        [
            ("realm1::f*", "name 'f*'"),
            ("realm1::", "name ''"),
            ("::fs", "realm of name ''"),
            ("*::fs", "realm of name '*'"),
            ("realm1,realm2::fs", "realm of name 'realm1,realm2'"),
        ],
    )
    def test_each_part_of_a_name_in_a_realm_is_one_name(self, name, shown):
        module = _module(name=name, state="absent", target_fs=None)
        blade = self._blade()
        run = _run_main(module, blade, None, real_read=True)
        module.exit_json.assert_called_once_with(changed=False)
        assert module.warn.call_args[0][0].startswith(shown + " is not")
        run["get_system"].assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("target_fs", ["fs-c*", "fs-copy,fs-copy2", "", "  "])
    def test_target_fs_is_not_looked_at(self, target_fs, check_mode):
        """state=absent does not use it"""
        module = _module(state="absent", target_fs=target_fs)
        module.check_mode = check_mode
        blade = self._blade()
        _run_main(module, blade, None, real_read=True)
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        assert blade.patch_file_system_snapshots.called is not check_mode

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "name, suffix",
        [("fs", "nosuch"), ("nosuch", "snap"), ("norealm::fs", "snap"), ("fs", None)],
    )
    def test_missing_snapshot_or_filesystem_is_unchanged(
        self, name, suffix, check_mode
    ):
        module = _module(
            name=name, suffix=suffix, state="absent", eradicate=True, target_fs=None
        )
        module.check_mode = check_mode
        blade = self._blade()
        _run_main(module, blade, None, real_read=True)
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        blade.get_file_systems.assert_not_called()
        blade.patch_file_system_snapshots.assert_not_called()
        blade.delete_file_system_snapshots.assert_not_called()

    @pytest.mark.parametrize(
        "name, suffix",
        [("FS", "SNAP"), (" fs ", " snap "), ("Fs", "snap  "), ("fs", "snap")],
    )
    def test_snapshot_is_destroyed_under_the_name_the_array_has(self, name, suffix):
        module = _module(name=name, suffix=suffix, state="absent", target_fs=None)
        blade = self._blade()
        _run_main(module, blade, None, real_read=True)
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        blade.get_file_system_snapshots.assert_called_once_with(
            names_or_owner_names=[name.strip() + "." + suffix.strip()]
        )
        blade.patch_file_system_snapshots.assert_called_once()
        assert blade.patch_file_system_snapshots.call_args.kwargs["names"] == [
            "fs.snap"
        ]
        blade.delete_file_system_snapshots.assert_not_called()

    @pytest.mark.parametrize("destroyed", [True, False])
    @pytest.mark.parametrize("name, suffix", [("FS", "SNAP"), (" fs ", " snap ")])
    def test_snapshot_is_eradicated_under_the_name_the_array_has(
        self, name, suffix, destroyed
    ):
        module = _module(
            name=name, suffix=suffix, state="absent", eradicate=True, target_fs=None
        )
        blade = self._blade()
        _as_the_array_reads(blade, _snapshot("fs.snap", destroyed=destroyed))
        _run_main(module, blade, None, real_read=True)
        module.exit_json.assert_called_once_with(changed=True)
        assert blade.patch_file_system_snapshots.called is not destroyed
        if not destroyed:
            assert blade.patch_file_system_snapshots.call_args.kwargs["names"] == [
                "fs.snap"
            ]
        blade.delete_file_system_snapshots.assert_called_once_with(names=["fs.snap"])

    def test_name_in_another_form_keeps_the_name_of_the_task(self):
        """Only letter case and white space are taken from the array"""
        module = _module(name="realm1::fs", state="absent", target_fs=None)
        blade = _blade(snapshots=[_snapshot("fs.snap")])
        blade.patch_file_system_snapshots.return_value = _response([])
        _run_main(module, blade, None, real_read=True)
        module.exit_json.assert_called_once_with(changed=True)
        assert blade.patch_file_system_snapshots.call_args.kwargs["names"] == [
            "realm1::fs.snap"
        ]

    @pytest.mark.parametrize("state", ["present", "restore", "copy"])
    def test_only_a_removing_task_is_settled_by_its_names(self, state):
        """Another state refuses such a name, as before"""
        module = _module(name="fs,fs2", state=state)
        blade = self._blade()
        _run_main(module, blade, _filesystem(), expect=FailJson)
        module.warn.assert_not_called()
        assert "is not the name of one filesystem or snapshot" in _fail_msg(module)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("state", ["absent", "present", "restore", "copy"])
    def test_context_not_in_the_fleet_fails_the_task(self, state, check_mode):
        module = _module(state=state, context="array9")
        module.check_mode = check_mode
        blade = _blade()
        blade.get_file_systems.return_value = _response([], 400, NO_ARRAY)
        blade.get_file_system_snapshots.return_value = _response([], 400, NO_ARRAY)
        _run_main(module, blade, None, expect=FailJson, real_read=True)
        assert _fail_msg(module) == (
            "Array array9 named in context is not in the fleet. "
            "Error: Cannot find array in fleet"
        )
        blade.patch_file_system_snapshots.assert_not_called()
        blade.post_file_system_snapshots.assert_not_called()
        blade.post_file_systems.assert_not_called()

    def test_that_answer_without_a_context_is_reported_as_it_is(self):
        module = _module(state="absent", target_fs=None)
        blade = _blade()
        blade.get_file_system_snapshots.return_value = _response([], 400, NO_ARRAY)
        _run_main(module, blade, None, expect=FailJson, real_read=True)
        assert _fail_msg(module) == "Failed to get snapshot fs.snap. Error: " + NO_ARRAY


class TestPurefbSnapCopyOfACopy:
    """The array creates no copy of a filesystem that is itself a copy"""

    @staticmethod
    def _source():
        """The filesystem fs, which is a copy of the filesystem origin"""
        return _copy(name="fs", of="origin", source_id=TWIN_ID)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("suffix", ["snap", None])
    def test_copy_of_a_copy_fails_in_both_modes(self, suffix, check_mode):
        module = _module(suffix=suffix)
        module.check_mode = check_mode
        blade = _blade(snapshots=[_snapshot()])
        _run_main(module, blade, self._source(), expect=FailJson)
        assert _fail_msg(module) == (
            "Filesystem fs is a copy of filesystem origin and the array creates "
            "no copy of a copy. Copy a snapshot of origin instead."
        )
        blade.post_file_systems.assert_not_called()
        module.exit_json.assert_not_called()

    def test_the_copies_of_the_source_are_not_read_for_it(self):
        module = _module()
        blade = _blade(snapshots=[_snapshot()])
        _run_main(module, blade, self._source(), expect=FailJson)
        for request in blade.get_file_systems.call_args_list:
            assert "filter" not in request.kwargs

    @pytest.mark.parametrize(
        "display_name, name, shown",
        [("realm1::origin", "origin", "realm1::origin"), (None, "origin", "origin")],
    )
    def test_the_source_is_named_as_the_array_names_it(self, display_name, name, shown):
        source = self._source()
        source.source.display_name = display_name
        source.source.name = name
        module = _module()
        module.check_mode = True
        blade = _blade(snapshots=[_snapshot()])
        _run_main(module, blade, source, expect=FailJson)
        assert "is a copy of filesystem {0} and".format(shown) in _fail_msg(module)

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_refusals_of_the_task_come_first(self, check_mode):
        module = _module(target_fs="realm1::fs-copy")
        module.check_mode = check_mode
        blade = _blade(snapshots=[_snapshot()])
        _run_main(module, blade, self._source(), expect=FailJson)
        assert "must be in the same realm" in _fail_msg(module)

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_existing_target_is_refused_for_the_target(self, check_mode):
        module = _module()
        module.check_mode = check_mode
        blade = _blade(snapshots=[_snapshot()], target=_filesystem(name="fs-copy"))
        _run_main(module, blade, self._source(), expect=FailJson)
        assert "already exists and is not a copy of fs" in _fail_msg(module)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("source_id", [None, "", FS_ID])
    def test_filesystem_that_is_no_copy_is_copied(self, source_id, check_mode):
        """A source without an id, or with the id of the filesystem itself"""
        source = _filesystem()
        source.source.id = source_id
        module = _module()
        module.check_mode = check_mode
        blade = _blade(snapshots=[_snapshot()])
        _run_main(module, blade, source)
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args.kwargs["changed"] is True
        assert blade.post_file_systems.called is not check_mode

    def test_filesystem_without_a_source_is_copied(self):
        source = _filesystem()
        del source.source
        module = _module()
        blade = _blade(snapshots=[_snapshot()])
        _run_main(module, blade, source)
        blade.post_file_systems.assert_called_once()


class TestLocalArrayName:
    """A member of a fleet and no context: the task is for the array asked"""

    TASKS = [
        ("absent", {}),
        ("absent", {"eradicate": True}),
        ("present", {"detach_all_policies": True}),
        ("present", {"detach_policies": ["policy1"]}),
        ("present", {}),
        ("restore", {}),
        ("copy", {}),
    ]

    @staticmethod
    def _member(arrays):
        blade = _blade(snapshots=[_snapshot()])
        blade.get_fleets.return_value = _response([Mock()])
        blade.get_arrays.return_value = arrays
        return blade

    @staticmethod
    def _refused(message):
        """An error answer of the SDK: it has no items"""
        res = Mock(spec=["status_code", "errors"])
        res.status_code = 403
        res.errors = [Mock(message=message)]
        return res

    @staticmethod
    def _nothing_sent(blade):
        blade.get_file_system_snapshots.assert_not_called()
        blade.get_file_systems.assert_not_called()
        for write in (
            blade.post_file_system_snapshots,
            blade.post_file_systems,
            blade.patch_file_system_snapshots,
            blade.delete_file_system_snapshots,
            blade.delete_file_system_snapshots_policies,
        ):
            write.assert_not_called()

    def test_the_array_asked_is_the_context(self):
        array = Mock()
        array.name = "array1"
        blade = self._member(_response([array]))
        blade.patch_file_system_snapshots.return_value = _response([])
        blade.delete_file_system_snapshots.return_value = _response([])
        module = _module(state="absent", eradicate=True)
        _run_main(module, blade, _filesystem())
        module.exit_json.assert_called_once_with(changed=True)
        for request in (
            blade.get_file_system_snapshots,
            blade.patch_file_system_snapshots,
            blade.delete_file_system_snapshots,
        ):
            assert request.call_args.kwargs["context_names"] == ["array1"]

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("state, options", TASKS)
    def test_refused_read_of_the_array_name_fails_the_task(
        self, state, options, check_mode
    ):
        blade = self._member(self._refused("Operation not permitted."))
        module = _module(state=state, **options)
        module.check_mode = check_mode
        _run_main(module, blade, _filesystem(), expect=FailJson)
        assert _fail_msg(module) == (
            "Failed to get the name of the array. Error: Operation not permitted."
        )
        module.exit_json.assert_not_called()
        self._nothing_sent(blade)

    @pytest.mark.parametrize("state, options", TASKS)
    def test_fleet_member_that_lists_no_array_fails_the_task(self, state, options):
        blade = self._member(_response([]))
        module = _module(state=state, **options)
        _run_main(module, blade, _filesystem(), expect=FailJson)
        assert _fail_msg(module) == (
            "Failed to get the name of the array. Error: the array returned "
            "no array."
        )
        module.exit_json.assert_not_called()
        self._nothing_sent(blade)


class TestContextOnAnArrayWithoutFleets:
    """Below REST 2.17 an array has no fleets and no request carries a context.

    Every request of the task is carried out on the array that receives it.
    A context that names that array asks for just that. A context that names
    another array fails the task, whatever its state and in check mode,
    before a filesystem or a snapshot is read and before anything is written.
    """

    NO_FLEET = (
        "Array {0} named in context is not in the fleet. Error: Purity//FB on "
        "array array1 (REST API version {1}) has no fleets, which start with "
        "REST API version 2.17."
    )
    # the task, the snapshot fs.snap as the array has it (exists, destroyed),
    # and the requests that change something
    TASKS = [
        ({"state": "present"}, None, ["post_file_system_snapshots"]),
        ({"state": "present"}, False, []),
        ({"state": "present"}, True, ["patch_file_system_snapshots"]),
        ({"state": "restore"}, False, ["post_file_systems"]),
        ({"state": "restore", "suffix": None}, False, ["post_file_systems"]),
        ({"state": "absent"}, False, ["patch_file_system_snapshots"]),
        (
            {"state": "absent", "eradicate": True},
            False,
            ["patch_file_system_snapshots", "delete_file_system_snapshots"],
        ),
        (
            {"state": "absent", "eradicate": True},
            True,
            ["delete_file_system_snapshots"],
        ),
        ({"state": "absent"}, None, []),
        (
            {"state": "present", "detach_all_policies": True},
            False,
            ["delete_file_system_snapshots_policies"],
        ),
        (
            {"state": "present", "detach_policies": ["policy1"]},
            False,
            ["delete_file_system_snapshots_policies"],
        ),
    ]
    WRITES = ("post_", "patch_", "delete_")

    @classmethod
    def _run(cls, task, snapshot, context, api_version="2.16", check_mode=False):
        snapshots = None
        if snapshot is not None:
            snap = _snapshot(destroyed=snapshot)
            policy = Mock()
            policy.name = "policy1"
            snap.policies = [policy]
            snapshots = [snap]
        blade = _blade(snapshots=snapshots)
        array = Mock()
        array.name = "array1"
        blade.get_arrays.return_value = _response([array])
        for write in (
            blade.patch_file_system_snapshots,
            blade.delete_file_system_snapshots,
            blade.delete_file_system_snapshots_policies,
        ):
            write.return_value = _response([])
        module = _module(target_fs=None, context=context, **task)
        module.check_mode = check_mode
        _run_main(
            module,
            blade,
            _filesystem(),
            api_version=api_version,
            expect=(ExitJson, FailJson),
        )
        return module, blade

    def _written(self, blade):
        return [
            request[0]
            for request in blade.mock_calls
            if request[0].startswith(self.WRITES)
        ]

    @staticmethod
    def _requests(blade):
        """The requests of a run: the method, its arguments and the values
        of those that are no stand-in for a model of the SDK. A suffix that
        the module made up from the time of day reads the same in every run."""
        return [
            (
                request[0],
                sorted(request[2]),
                sorted(
                    (key, re.sub(r"snap-\d+", "snap-<time>", repr(value)))
                    for key, value in request[2].items()
                    if isinstance(value, (str, bool, int, list))
                ),
            )
            for request in blade.mock_calls
        ]

    def test_module_runs_with_the_check_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        assert (
            sys.modules[MODULE].fail_if_context_without_fleet
            is real_common.fail_if_context_without_fleet
        )

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("api_version", ["2.15", "2.16"])
    @pytest.mark.parametrize("context", ["array2", "array1,array2", "fleet1"])
    @pytest.mark.parametrize("task,snapshot,writes", TASKS)
    def test_context_that_names_another_array_fails_before_any_request(
        self, task, snapshot, writes, context, api_version, check_mode
    ):
        module, blade = self._run(task, snapshot, context, api_version, check_mode)
        module.exit_json.assert_not_called()
        assert _fail_msg(module) == self.NO_FLEET.format(context, api_version)
        # no filesystem and no snapshot was read: only the name of the array
        assert blade.mock_calls == [call.get_arrays()]

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("api_version", ["2.15", "2.16"])
    @pytest.mark.parametrize("context", ["array1", "ARRAY1", " array1 "])
    @pytest.mark.parametrize("task,snapshot,writes", TASKS)
    def test_context_that_names_the_array_itself_is_carried_out_on_it(
        self, task, snapshot, writes, context, api_version, check_mode
    ):
        """What the same task sends without a context, after one read of
        the name of the array."""
        module, blade = self._run(task, snapshot, context, api_version, check_mode)
        plain, twin = self._run(task, snapshot, "", api_version, check_mode)
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args == plain.exit_json.call_args
        assert module.exit_json.call_args.kwargs["changed"] is bool(writes)
        assert blade.mock_calls[0] == call.get_arrays()
        assert self._requests(blade)[1:] == self._requests(twin)
        assert twin.get_arrays.call_count == 0
        assert self._written(blade) == ([] if check_mode else writes)
        for request in blade.mock_calls:
            assert "context_names" not in request[2]

    @pytest.mark.parametrize("api_version", ["2.15", "2.16", "2.17", "2.30"])
    @pytest.mark.parametrize("task,snapshot,writes", TASKS)
    def test_task_without_a_context_does_not_read_the_name_of_the_array(
        self, task, snapshot, writes, api_version
    ):
        module, blade = self._run(task, snapshot, "", api_version)
        module.fail_json.assert_not_called()
        assert blade.get_arrays.call_count == 0
        assert self._written(blade) == writes
        for request in blade.mock_calls:
            assert "context_names" not in request[2]

    @pytest.mark.parametrize("api_version", ["2.17", "2.24", "2.30"])
    @pytest.mark.parametrize("task,snapshot,writes", TASKS)
    def test_array_with_fleets_is_left_to_answer_for_the_context(
        self, task, snapshot, writes, api_version
    ):
        """Unchanged: from REST 2.17 every request carries the context and
        the name of the array is not read for it."""
        module, blade = self._run(task, snapshot, "array2", api_version)
        module.fail_json.assert_not_called()
        assert blade.get_arrays.call_count == 0
        assert self._written(blade) == writes
        assert blade.mock_calls
        for request in blade.mock_calls:
            assert request[2]["context_names"] == ["array2"]

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("answer", ["refused", "empty", "no name"])
    @pytest.mark.parametrize("state", ["present", "restore", "absent", "copy"])
    def test_name_of_the_array_that_cannot_be_read_fails_the_task(
        self, state, answer, check_mode
    ):
        blade = _blade(snapshots=[_snapshot()])
        refused = Mock(spec=["status_code", "errors"])
        refused.status_code = 403
        refused.errors = [Mock(message=REFUSED)]
        unnamed = Mock()
        unnamed.name = None
        blade.get_arrays.return_value = {
            "refused": refused,
            "empty": _response([]),
            "no name": _response([unnamed]),
        }[answer]
        module = _module(state=state, context="array2")
        module.check_mode = check_mode
        _run_main(module, blade, _filesystem(), api_version="2.16", expect=FailJson)
        assert _fail_msg(module) == (
            "Failed to read the name of the array, which context array2 is "
            "compared with. Error: "
            + (REFUSED if answer == "refused" else "The array returned no name.")
        )
        assert blade.mock_calls == [call.get_arrays()]

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "context, api_version, message",
        [
            ("array2", "2.16", NO_FLEET.format("array2", "2.16")),
            ("array1", "2.16", "Minimum FlashBlade REST version for keep_for: 2.31"),
            ("", "2.16", "Minimum FlashBlade REST version for keep_for: 2.31"),
            ("array2", "2.30", "Minimum FlashBlade REST version for keep_for: 2.31"),
        ],
    )
    def test_keep_for_is_refused_as_before_once_the_context_is_settled(
        self, context, api_version, message, check_mode
    ):
        """The context is settled first; keep_for is judged as it was."""
        module, blade = self._run(
            {"state": "present", "keep_for": 60}, None, context, api_version, check_mode
        )
        module.exit_json.assert_not_called()
        assert _fail_msg(module) == message
        assert self._written(blade) == []

    @pytest.mark.parametrize("context", ["", "array2"])
    def test_keep_for_is_sent_as_before_where_the_array_takes_it(self, context):
        module, blade = self._run(
            {"state": "present", "keep_for": 60}, None, context, "2.31"
        )
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args.kwargs["changed"] is True
        assert self._written(blade) == ["post_file_system_snapshots"]
        assert blade.get_arrays.call_count == 0

    @pytest.mark.parametrize("state", ["absent", "present"])
    def test_removal_of_what_no_name_names_is_settled_before_the_context(self, state):
        """Unchanged: what the names of the task alone decide comes before
        the array is contacted."""
        options = {} if state == "absent" else {"detach_all_policies": True}
        module = _module(
            name="fs*", state=state, target_fs=None, context="array2", **options
        )
        blade = _blade()
        got = _run_main(module, blade, _filesystem(), api_version="2.16")
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once()
        got["get_system"].assert_not_called()
        assert blade.mock_calls == []
