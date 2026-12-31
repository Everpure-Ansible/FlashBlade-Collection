# Copyright: (c) 2026, Everpure Ansible Team <pure-ansible-team@everpuredata.com>
# GNU General Public License v3.0+ (see COPYING.GPLv3 or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Unit tests for purefb_fs_junction module."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import fnmatch
import importlib
import sys
import multiprocessing
import ctypes
from unittest.mock import Mock, call, patch, MagicMock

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

# The real vendored LooseVersion, so the version gate is exercised for real.
from plugins.module_utils.version import LooseVersion as RealLooseVersion
from plugins.modules.purefb_fs_junction import (
    main,
    _context_kwargs,
    _norm_path,
    _realm,
    _leaf,
    _qualify,
    _same_fs,
    _same_name,
    _get_junction,
    _junction_facts,
    _name_holders,
    _name_refused,
    _stored_realm,
)

REALM_REFUSED = "Realms for File system (projects) and File system (alpha) don't match"

NAME_REFUSED = "Cannot create the filesystem junction since it already exists"

MOD = "plugins.modules.purefb_fs_junction"
# What the array says to a request whose context names no array of the fleet.
NOT_IN_FLEET = "Cannot find array in fleet"
# The reasons the name check of the collection gives in its warning.
LIST_OR_PATTERN = "the array reads a comma as a separator of names and * as a pattern"
EMPTY = "it is empty"
CONTROL_CHARACTER = "it holds a control character"


@pytest.fixture(autouse=True)
def fleet_message_of_the_collection():
    """Give the module the function that words a context outside the fleet.

    The module imports it from module_utils, which this file replaces with a
    stand-in. The function itself needs no client.
    """
    common = importlib.import_module("plugins.module_utils.common")
    with patch(MOD + ".context_not_in_fleet", common.context_not_in_fleet):
        yield


def _base_params(**overrides):
    params = {
        "name": "projects-alpha",
        "state": "present",
        "origin_fs": "projects",
        "destination_fs": "alpha",
        "path": "/alpha",
        "use_existing_directory": False,
        "recreate": False,
        "context": "",
    }
    params.update(overrides)
    return params


def _junction(name="projects-alpha", origin="projects", dest="alpha", path="/alpha"):
    origin_ref = Mock(spec=["name"])
    origin_ref.name = origin
    dest_ref = Mock(spec=["name"])
    dest_ref.name = dest
    junction = Mock(
        spec=[
            "name",
            "origin_file_system",
            "destination_file_system",
            "junction_origin_path",
            "status",
        ]
    )
    junction.name = name
    junction.origin_file_system = origin_ref
    junction.destination_file_system = dest_ref
    junction.junction_origin_path = path
    junction.status = "CONNECTED"
    return junction


def _module(params, check_mode=False):
    module = Mock()
    module.exit_json = Mock(side_effect=SystemExit)
    module.fail_json = Mock(side_effect=SystemExit)
    module.params = params
    module.check_mode = check_mode
    return module


def _blade(
    existing=None, get_status=200, holders=None, holders_status=200, get_error=None
):
    """Return a client mock.

    A lookup by names answers with ``existing``; the lookup by filter, which
    searches every scope for the leaf name, answers with ``holders``. A
    refused lookup by names carries ``get_error`` as the message of the
    array.
    """
    blade = Mock()
    blade.get_versions.return_value.items = ["2.25", "2.30"]

    def _get(**kwargs):
        if "filter" in kwargs:
            return Mock(status_code=holders_status, items=list(holders or []))
        return Mock(
            status_code=get_status,
            items=[existing] if existing else [],
            errors=[Mock(message=get_error)] if get_error else [],
        )

    blade.get_file_system_junctions.side_effect = _get
    # the file systems of a task exist, unless a test says otherwise
    file_system = Mock(spec=["name", "destroyed"])
    file_system.name = "projects"
    file_system.destroyed = False
    blade.get_file_systems.return_value = Mock(
        status_code=200, items=[file_system], errors=[]
    )
    post_response = Mock()
    post_response.status_code = 200
    post_response.items = [_junction()]
    blade.post_file_system_junctions.return_value = post_response
    delete_response = Mock()
    delete_response.status_code = 200
    blade.delete_file_system_junctions.return_value = delete_response
    return blade


def _run_main():
    try:
        main()
    except SystemExit:
        pass


class TestPurefbFsJunction:
    """Test cases for purefb_fs_junction module"""

    # ---------------- helper-function unit tests ----------------

    def test_context_kwargs_returns_empty_without_context(self):
        module = Mock()
        module.params = {"context": ""}
        assert _context_kwargs(module) == {}

    def test_context_kwargs_returns_kwargs_when_set(self):
        module = Mock()
        module.params = {"context": "peer1"}
        assert _context_kwargs(module) == {"context_names": ["peer1"]}

    def test_norm_path_adds_leading_slash_and_strips_trailing(self):
        assert _norm_path("alpha") == "/alpha"
        assert _norm_path("/alpha") == "/alpha"
        assert _norm_path("/alpha/") == "/alpha"
        assert _norm_path("a/b") == "/a/b"
        assert _norm_path(None) is None

    def test_realm_prefix(self):
        assert _realm("realm1::fs1") == "realm1"
        assert _realm("fs1") == ""
        assert _realm(None) == ""

    def test_leaf_strips_realm_prefix(self):
        assert _leaf("realm1::j1") == "j1"
        assert _leaf("j1") == "j1"

    def test_qualify_adds_the_realm_of_the_junction(self):
        assert _qualify("fs1", "realm1") == "realm1::fs1"
        assert _qualify("realm1::fs1", "realm1") == "realm1::fs1"
        assert _qualify("fs1", "") == "fs1"
        assert _qualify(None, "realm1") is None

    def test_junction_facts_qualifies_file_systems_of_a_realm_junction(self):
        """The array reports the references bare; the facts carry the realm"""
        facts = _junction_facts(_junction(name="realm1::projects-alpha"))
        assert facts == {
            "name": "realm1::projects-alpha",
            "origin_fs": "realm1::projects",
            "destination_fs": "realm1::alpha",
            "path": "/alpha",
            "status": "CONNECTED",
        }
        # references that already carry the prefix are left alone
        facts = _junction_facts(
            _junction(
                name="realm1::projects-alpha",
                origin="realm1::projects",
                dest="realm1::alpha",
            )
        )
        assert facts["origin_fs"] == "realm1::projects"
        assert facts["destination_fs"] == "realm1::alpha"

    def test_name_refused_tells_the_name_from_the_path(self):
        assert _name_refused(NAME_REFUSED)
        assert not _name_refused(
            "Local junction origin path already exists, "
            "--use-existing-directory flag is required"
        )
        assert not _name_refused(
            "Local junction already exists on provided path, "
            "please provide another path"
        )
        assert not _name_refused("File system does not exist.")
        assert not _name_refused(None)

    def test_name_holders_searches_every_scope_for_the_leaf(self):
        module = Mock()
        module.params = _base_params(name="realm1::projects-alpha", context="peer1")
        blade = _blade(holders=[_junction(name="realm2::projects-alpha")])

        assert _name_holders(module, blade) == ["realm2::projects-alpha"]
        blade.get_file_system_junctions.assert_called_once_with(
            filter="name='projects-alpha' or name='*::projects-alpha'",
            context_names=["peer1"],
        )

    def test_name_holders_returns_none_when_the_lookup_fails(self):
        module = Mock()
        module.params = _base_params()
        assert _name_holders(module, _blade(holders_status=400)) is None

    def test_junction_facts_reads_references(self):
        facts = _junction_facts(_junction())
        assert facts == {
            "name": "projects-alpha",
            "origin_fs": "projects",
            "destination_fs": "alpha",
            "path": "/alpha",
            "status": "CONNECTED",
        }

    def test_get_junction_returns_first_item(self):
        module = Mock()
        module.params = _base_params()
        existing = _junction()
        blade = _blade(existing=existing)

        assert _get_junction(module, blade) is existing
        blade.get_file_system_junctions.assert_called_once_with(
            names=["projects-alpha"]
        )

    def test_get_junction_passes_context(self):
        module = Mock()
        module.params = _base_params(context="peer1")
        blade = _blade(existing=_junction())

        _get_junction(module, blade)
        blade.get_file_system_junctions.assert_called_once_with(
            names=["projects-alpha"], context_names=["peer1"]
        )

    def test_get_junction_returns_none_when_empty(self):
        module = Mock()
        module.params = _base_params()
        assert _get_junction(module, _blade()) is None

    @patch(
        "plugins.modules.purefb_fs_junction.get_error_message",
        return_value="Cannot find array in fleet",
    )
    def test_get_junction_fails_on_error(self, mock_get_error_message):
        """A failed read fails the task instead of reading as absent"""
        module = _module(_base_params(context="nosucharray"))
        blade = _blade(get_status=400, get_error=NOT_IN_FLEET)

        try:
            _get_junction(module, blade)
        except SystemExit:
            pass

        module.fail_json.assert_called_once_with(
            msg=(
                "Array nosucharray named in context is not in the fleet. "
                "Error: Cannot find array in fleet"
            )
        )

    # ---------------- main() flows ----------------

    @patch("plugins.modules.purefb_fs_junction.LooseVersion")
    @patch("plugins.modules.purefb_fs_junction.Reference")
    @patch("plugins.modules.purefb_fs_junction.FileSystemJunction")
    @patch("plugins.modules.purefb_fs_junction.get_system")
    @patch("plugins.modules.purefb_fs_junction.AnsibleModule")
    @patch("plugins.modules.purefb_fs_junction.HAS_PYPURECLIENT", True)
    def test_main_creates_junction(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_fsj,
        mock_reference,
        mock_loose_version,
    ):
        """A missing junction is created with the array creating the directory"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = _module(_base_params(path="alpha"))
        mock_ansible_module.return_value = module
        blade = _blade()
        mock_get_system.return_value = blade

        _run_main()

        mock_reference.assert_called_once_with(name="alpha")
        mock_fsj.assert_called_once_with(
            destination_file_system=mock_reference.return_value,
            junction_origin_path="/alpha",
        )
        blade.post_file_system_junctions.assert_called_once_with(
            names=["projects-alpha"],
            origin_file_system_names=["projects"],
            file_system_junction=mock_fsj.return_value,
            use_existing_directory=False,
        )
        blade.delete_file_system_junctions.assert_not_called()
        module.exit_json.assert_called_once()
        assert module.exit_json.call_args[1]["changed"] is True
        assert module.exit_json.call_args[1]["junction"]["status"] == "CONNECTED"
        assert module.exit_json.call_args[1]["junction"]["path"] == "/alpha"

    @patch("plugins.modules.purefb_fs_junction.LooseVersion")
    @patch("plugins.modules.purefb_fs_junction.Reference")
    @patch("plugins.modules.purefb_fs_junction.FileSystemJunction")
    @patch("plugins.modules.purefb_fs_junction.get_system")
    @patch("plugins.modules.purefb_fs_junction.AnsibleModule")
    @patch("plugins.modules.purefb_fs_junction.HAS_PYPURECLIENT", True)
    def test_main_creates_junction_on_existing_directory_with_context(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_fsj,
        mock_reference,
        mock_loose_version,
    ):
        """use_existing_directory and context are passed through to the POST"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = _module(_base_params(use_existing_directory=True, context="peer1"))
        mock_ansible_module.return_value = module
        blade = _blade()
        mock_get_system.return_value = blade

        _run_main()

        blade.post_file_system_junctions.assert_called_once_with(
            names=["projects-alpha"],
            origin_file_system_names=["projects"],
            file_system_junction=mock_fsj.return_value,
            use_existing_directory=True,
            context_names=["peer1"],
        )
        assert module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_fs_junction.LooseVersion")
    @patch("plugins.modules.purefb_fs_junction.get_system")
    @patch("plugins.modules.purefb_fs_junction.AnsibleModule")
    @patch("plugins.modules.purefb_fs_junction.HAS_PYPURECLIENT", True)
    def test_main_create_check_mode_skips_post(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """Check mode reports changed with the requested values and no POST"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = _module(_base_params(path="alpha"), check_mode=True)
        mock_ansible_module.return_value = module
        blade = _blade()
        mock_get_system.return_value = blade

        _run_main()

        blade.post_file_system_junctions.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True
        assert module.exit_json.call_args[1]["junction"] == {
            "name": "projects-alpha",
            "origin_fs": "projects",
            "destination_fs": "alpha",
            "path": "/alpha",
            "status": None,
        }

    @patch("plugins.modules.purefb_fs_junction.LooseVersion")
    @patch("plugins.modules.purefb_fs_junction.Reference")
    @patch("plugins.modules.purefb_fs_junction.FileSystemJunction")
    @patch("plugins.modules.purefb_fs_junction.get_system")
    @patch("plugins.modules.purefb_fs_junction.AnsibleModule")
    @patch("plugins.modules.purefb_fs_junction.HAS_PYPURECLIENT", True)
    def test_main_create_fails_on_api_error(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_fsj,
        mock_reference,
        mock_loose_version,
    ):
        """A failed POST is surfaced through fail_json"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = _module(_base_params())
        mock_ansible_module.return_value = module
        blade = _blade()
        blade.post_file_system_junctions.return_value = Mock(status_code=400, errors=[])
        mock_get_system.return_value = blade

        _run_main()

        module.fail_json.assert_called_once()
        assert (
            "Failed to create file system junction projects-alpha"
            in module.fail_json.call_args[1]["msg"]
        )
        module.exit_json.assert_not_called()

    @patch("plugins.modules.purefb_fs_junction.LooseVersion")
    @patch("plugins.modules.purefb_fs_junction.get_system")
    @patch("plugins.modules.purefb_fs_junction.AnsibleModule")
    @patch("plugins.modules.purefb_fs_junction.HAS_PYPURECLIENT", True)
    def test_main_idempotent_when_junction_matches(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """A matching junction (path given without a leading slash) is a no-op"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = _module(_base_params(path="alpha/"))
        mock_ansible_module.return_value = module
        blade = _blade(existing=_junction(path="/alpha"))
        mock_get_system.return_value = blade

        _run_main()

        blade.post_file_system_junctions.assert_not_called()
        blade.delete_file_system_junctions.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False
        assert module.exit_json.call_args[1]["junction"]["status"] == "CONNECTED"

    @patch("plugins.modules.purefb_fs_junction.LooseVersion")
    @patch("plugins.modules.purefb_fs_junction.get_system")
    @patch("plugins.modules.purefb_fs_junction.AnsibleModule")
    @patch("plugins.modules.purefb_fs_junction.HAS_PYPURECLIENT", True)
    def test_main_drift_without_recreate_fails(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """A differing junction fails because junctions are immutable"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = _module(_base_params(path="/beta", destination_fs="beta"))
        mock_ansible_module.return_value = module
        blade = _blade(existing=_junction())
        mock_get_system.return_value = blade

        _run_main()

        blade.post_file_system_junctions.assert_not_called()
        blade.delete_file_system_junctions.assert_not_called()
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "cannot be modified" in msg
        assert "recreate=true" in msg
        assert "destination_fs alpha -> beta" in msg
        assert "path /alpha -> /beta" in msg

    @patch("plugins.modules.purefb_fs_junction.LooseVersion")
    @patch("plugins.modules.purefb_fs_junction.Reference")
    @patch("plugins.modules.purefb_fs_junction.FileSystemJunction")
    @patch("plugins.modules.purefb_fs_junction.get_system")
    @patch("plugins.modules.purefb_fs_junction.AnsibleModule")
    @patch("plugins.modules.purefb_fs_junction.HAS_PYPURECLIENT", True)
    def test_main_drift_with_recreate_deletes_then_creates(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_fsj,
        mock_reference,
        mock_loose_version,
    ):
        """recreate=true deletes the junction and creates it again"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = _module(_base_params(path="/beta", recreate=True))
        mock_ansible_module.return_value = module
        blade = _blade(existing=_junction())
        blade.post_file_system_junctions.return_value.items = [_junction(path="/beta")]
        mock_get_system.return_value = blade
        calls = []
        blade.delete_file_system_junctions.side_effect = lambda **kw: (
            calls.append("delete"),
            Mock(status_code=200),
        )[1]
        blade.post_file_system_junctions.side_effect = lambda **kw: (
            calls.append("post"),
            Mock(status_code=200, items=[_junction(path="/beta")]),
        )[1]

        _run_main()

        assert calls == ["delete", "post"]
        blade.delete_file_system_junctions.assert_called_once_with(
            names=["projects-alpha"]
        )
        mock_fsj.assert_called_once_with(
            destination_file_system=mock_reference.return_value,
            junction_origin_path="/beta",
        )
        # a new path means a new directory, so the requested flag is kept
        post_kwargs = blade.post_file_system_junctions.call_args[1]
        assert post_kwargs["use_existing_directory"] is False
        assert module.exit_json.call_args[1]["changed"] is True
        assert module.exit_json.call_args[1]["junction"]["path"] == "/beta"

    @patch("plugins.modules.purefb_fs_junction.LooseVersion")
    @patch("plugins.modules.purefb_fs_junction.Reference")
    @patch("plugins.modules.purefb_fs_junction.FileSystemJunction")
    @patch("plugins.modules.purefb_fs_junction.get_system")
    @patch("plugins.modules.purefb_fs_junction.AnsibleModule")
    @patch("plugins.modules.purefb_fs_junction.HAS_PYPURECLIENT", True)
    def test_main_recreate_on_same_directory_reuses_it(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_fsj,
        mock_reference,
        mock_loose_version,
    ):
        """A destination-only recreate POSTs with use_existing_directory=True

        The DELETE leaves the junction directory in the origin file system,
        so re-creating on the same origin and path must reuse it even though
        the caller left use_existing_directory at its default.
        """
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = _module(_base_params(destination_fs="beta", recreate=True))
        mock_ansible_module.return_value = module
        blade = _blade(existing=_junction())
        mock_get_system.return_value = blade
        calls = []
        blade.delete_file_system_junctions.side_effect = lambda **kw: (
            calls.append("delete"),
            Mock(status_code=200),
        )[1]
        blade.post_file_system_junctions.side_effect = lambda **kw: (
            calls.append("post"),
            Mock(status_code=200, items=[_junction(dest="beta")]),
        )[1]

        _run_main()

        assert calls == ["delete", "post"]
        mock_reference.assert_called_once_with(name="beta")
        blade.post_file_system_junctions.assert_called_once_with(
            names=["projects-alpha"],
            origin_file_system_names=["projects"],
            file_system_junction=mock_fsj.return_value,
            use_existing_directory=True,
        )
        assert module.exit_json.call_args[1]["changed"] is True
        assert module.exit_json.call_args[1]["junction"]["destination_fs"] == "beta"

    @patch("plugins.modules.purefb_fs_junction.LooseVersion")
    @patch("plugins.modules.purefb_fs_junction.Reference")
    @patch("plugins.modules.purefb_fs_junction.FileSystemJunction")
    @patch("plugins.modules.purefb_fs_junction.get_system")
    @patch("plugins.modules.purefb_fs_junction.AnsibleModule")
    @patch("plugins.modules.purefb_fs_junction.HAS_PYPURECLIENT", True)
    def test_main_recreate_post_failure_reports_deleted_junction(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_fsj,
        mock_reference,
        mock_loose_version,
    ):
        """A failed POST after the DELETE says the old junction is gone"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = _module(_base_params(path="/beta", recreate=True))
        mock_ansible_module.return_value = module
        blade = _blade(existing=_junction())
        blade.post_file_system_junctions.return_value = Mock(status_code=400, errors=[])
        mock_get_system.return_value = blade

        _run_main()

        blade.delete_file_system_junctions.assert_called_once()
        blade.post_file_system_junctions.assert_called_once()
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert (
            "File system junction projects-alpha was deleted but re-creating it "
            "failed" in msg
        )
        module.exit_json.assert_not_called()
        # the name was the junction's own, so no other scope is searched
        assert blade.get_file_system_junctions.call_count == 1

    @patch("plugins.modules.purefb_fs_junction.LooseVersion")
    @patch("plugins.modules.purefb_fs_junction.get_system")
    @patch("plugins.modules.purefb_fs_junction.AnsibleModule")
    @patch("plugins.modules.purefb_fs_junction.HAS_PYPURECLIENT", True)
    def test_main_idempotent_when_array_reports_bare_realm_names(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """Realm-scoped request matches references reported without the prefix"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = _module(
            _base_params(
                name="realm1::projects-alpha",
                origin_fs="realm1::projects",
                destination_fs="realm1::alpha",
            )
        )
        mock_ansible_module.return_value = module
        blade = _blade(existing=_junction(name="realm1::projects-alpha"))
        mock_get_system.return_value = blade

        _run_main()

        blade.post_file_system_junctions.assert_not_called()
        blade.delete_file_system_junctions.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False
        assert module.exit_json.call_args[1]["junction"] == {
            "name": "realm1::projects-alpha",
            "origin_fs": "realm1::projects",
            "destination_fs": "realm1::alpha",
            "path": "/alpha",
            "status": "CONNECTED",
        }

    @patch("plugins.modules.purefb_fs_junction.LooseVersion")
    @patch("plugins.modules.purefb_fs_junction.get_system")
    @patch("plugins.modules.purefb_fs_junction.AnsibleModule")
    @patch("plugins.modules.purefb_fs_junction.HAS_PYPURECLIENT", True)
    def test_main_drift_detected_with_bare_realm_names(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """A different destination is still drift when the array omits the prefix"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = _module(
            _base_params(
                name="realm1::projects-alpha",
                origin_fs="realm1::projects",
                destination_fs="realm1::beta",
            )
        )
        mock_ansible_module.return_value = module
        blade = _blade(existing=_junction(name="realm1::projects-alpha"))
        mock_get_system.return_value = blade

        _run_main()

        blade.post_file_system_junctions.assert_not_called()
        blade.delete_file_system_junctions.assert_not_called()
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "destination_fs realm1::alpha -> realm1::beta" in msg
        assert "origin_fs" not in msg

    @patch("plugins.modules.purefb_fs_junction.LooseVersion")
    @patch("plugins.modules.purefb_fs_junction.get_system")
    @patch("plugins.modules.purefb_fs_junction.AnsibleModule")
    @patch("plugins.modules.purefb_fs_junction.HAS_PYPURECLIENT", True)
    def test_main_drift_with_recreate_check_mode(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """recreate in check mode reports changed without any write"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = _module(
            _base_params(origin_fs="archive", recreate=True), check_mode=True
        )
        mock_ansible_module.return_value = module
        blade = _blade(existing=_junction())
        mock_get_system.return_value = blade

        _run_main()

        blade.delete_file_system_junctions.assert_not_called()
        blade.post_file_system_junctions.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True
        assert module.exit_json.call_args[1]["junction"]["origin_fs"] == "archive"
        assert module.exit_json.call_args[1]["junction"]["status"] is None

    @patch("plugins.modules.purefb_fs_junction.LooseVersion")
    @patch("plugins.modules.purefb_fs_junction.get_system")
    @patch("plugins.modules.purefb_fs_junction.AnsibleModule")
    @patch("plugins.modules.purefb_fs_junction.HAS_PYPURECLIENT", True)
    def test_main_recreate_delete_failure_is_surfaced(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """A failed DELETE during recreate stops before the POST"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = _module(_base_params(path="/beta", recreate=True))
        mock_ansible_module.return_value = module
        blade = _blade(existing=_junction())
        blade.delete_file_system_junctions.return_value = Mock(
            status_code=400, errors=[]
        )
        mock_get_system.return_value = blade

        _run_main()

        blade.post_file_system_junctions.assert_not_called()
        module.fail_json.assert_called_once()
        assert (
            "Failed to delete file system junction projects-alpha"
            in module.fail_json.call_args[1]["msg"]
        )

    @patch("plugins.modules.purefb_fs_junction.LooseVersion")
    @patch("plugins.modules.purefb_fs_junction.get_system")
    @patch("plugins.modules.purefb_fs_junction.AnsibleModule")
    @patch("plugins.modules.purefb_fs_junction.HAS_PYPURECLIENT", True)
    def test_main_absent_deletes_junction(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """state=absent deletes an existing junction"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = _module(
            _base_params(state="absent", origin_fs=None, destination_fs=None, path=None)
        )
        mock_ansible_module.return_value = module
        blade = _blade(existing=_junction())
        mock_get_system.return_value = blade

        _run_main()

        blade.delete_file_system_junctions.assert_called_once_with(
            names=["projects-alpha"]
        )
        blade.post_file_system_junctions.assert_not_called()
        module.exit_json.assert_called_once()
        assert module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_fs_junction.LooseVersion")
    @patch("plugins.modules.purefb_fs_junction.get_system")
    @patch("plugins.modules.purefb_fs_junction.AnsibleModule")
    @patch("plugins.modules.purefb_fs_junction.HAS_PYPURECLIENT", True)
    def test_main_absent_check_mode_skips_delete(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """state=absent in check mode reports changed without DELETE"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = _module(_base_params(state="absent"), check_mode=True)
        mock_ansible_module.return_value = module
        blade = _blade(existing=_junction())
        mock_get_system.return_value = blade

        _run_main()

        blade.delete_file_system_junctions.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_fs_junction.LooseVersion")
    @patch("plugins.modules.purefb_fs_junction.get_system")
    @patch("plugins.modules.purefb_fs_junction.AnsibleModule")
    @patch("plugins.modules.purefb_fs_junction.HAS_PYPURECLIENT", True)
    def test_main_absent_idempotent_when_missing(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """state=absent on a missing junction is a no-op"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = _module(_base_params(state="absent"))
        mock_ansible_module.return_value = module
        blade = _blade()
        mock_get_system.return_value = blade

        _run_main()

        blade.delete_file_system_junctions.assert_not_called()
        module.exit_json.assert_called_once()
        assert module.exit_json.call_args[1]["changed"] is False

    @patch("plugins.modules.purefb_fs_junction.LooseVersion")
    @patch("plugins.modules.purefb_fs_junction.get_system")
    @patch("plugins.modules.purefb_fs_junction.AnsibleModule")
    @patch("plugins.modules.purefb_fs_junction.HAS_PYPURECLIENT", True)
    def test_main_absent_fails_on_api_error(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """A failed DELETE is surfaced verbatim through fail_json"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = _module(_base_params(state="absent"))
        mock_ansible_module.return_value = module
        blade = _blade(existing=_junction())
        blade.delete_file_system_junctions.return_value = Mock(
            status_code=400, errors=[]
        )
        mock_get_system.return_value = blade

        _run_main()

        module.fail_json.assert_called_once()
        assert (
            "Failed to delete file system junction projects-alpha"
            in module.fail_json.call_args[1]["msg"]
        )

    @patch("plugins.modules.purefb_fs_junction.LooseVersion")
    @patch("plugins.modules.purefb_fs_junction.get_system")
    @patch("plugins.modules.purefb_fs_junction.AnsibleModule")
    @patch("plugins.modules.purefb_fs_junction.HAS_PYPURECLIENT", True)
    def test_main_version_gate(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """An array below REST 2.25 is refused before any junction call"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=True)
        module = _module(_base_params())
        mock_ansible_module.return_value = module
        blade = _blade()
        blade.get_versions.return_value.items = ["2.24"]
        mock_get_system.return_value = blade

        _run_main()

        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "FlashBlade REST version not supported" in msg
        assert "2.25" in msg
        blade.get_file_system_junctions.assert_not_called()
        blade.post_file_system_junctions.assert_not_called()

    @patch("plugins.modules.purefb_fs_junction.LooseVersion")
    @patch("plugins.modules.purefb_fs_junction.get_system")
    @patch("plugins.modules.purefb_fs_junction.AnsibleModule")
    @patch("plugins.modules.purefb_fs_junction.HAS_PYPURECLIENT", True)
    def test_main_realm_prefix_required_on_junction_name(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """A bare junction name on realm-scoped file systems fails clearly"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = _module(
            _base_params(origin_fs="realm1::projects", destination_fs="realm1::alpha")
        )
        mock_ansible_module.return_value = module
        blade = _blade()
        mock_get_system.return_value = blade

        _run_main()

        blade.post_file_system_junctions.assert_not_called()
        module.fail_json.assert_called_once()
        assert "realm1::projects-alpha" in module.fail_json.call_args[1]["msg"]

    @patch("plugins.modules.purefb_fs_junction.LooseVersion")
    @patch("plugins.modules.purefb_fs_junction.get_system")
    @patch("plugins.modules.purefb_fs_junction.AnsibleModule")
    @patch("plugins.modules.purefb_fs_junction.HAS_PYPURECLIENT", True)
    def test_main_realm_mismatch_between_file_systems(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """Origin and destination in different realms fail before the POST"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = _module(
            _base_params(name="realm1::projects-alpha", origin_fs="realm1::projects")
        )
        mock_ansible_module.return_value = module
        blade = _blade()
        mock_get_system.return_value = blade

        _run_main()

        blade.post_file_system_junctions.assert_not_called()
        module.fail_json.assert_called_once()
        assert "must be in the same realm" in module.fail_json.call_args[1]["msg"]

    @patch("plugins.modules.purefb_fs_junction.LooseVersion")
    @patch("plugins.modules.purefb_fs_junction.Reference")
    @patch("plugins.modules.purefb_fs_junction.FileSystemJunction")
    @patch("plugins.modules.purefb_fs_junction.get_system")
    @patch("plugins.modules.purefb_fs_junction.AnsibleModule")
    @patch("plugins.modules.purefb_fs_junction.HAS_PYPURECLIENT", True)
    def test_main_realm_scoped_create(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_fsj,
        mock_reference,
        mock_loose_version,
    ):
        """Consistently realm-scoped names pass validation and are created"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = _module(
            _base_params(
                name="realm1::projects-alpha",
                origin_fs="realm1::projects",
                destination_fs="realm1::alpha",
            )
        )
        mock_ansible_module.return_value = module
        blade = _blade()
        mock_get_system.return_value = blade

        _run_main()

        blade.post_file_system_junctions.assert_called_once()
        assert module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_fs_junction.get_system")
    @patch("plugins.modules.purefb_fs_junction.AnsibleModule")
    @patch("plugins.modules.purefb_fs_junction.HAS_PYPURECLIENT", False)
    def test_main_requires_sdk(self, mock_ansible_module, mock_get_system):
        """Missing py-pure-client fails before contacting the array"""
        module = _module(_base_params())
        mock_ansible_module.return_value = module

        _run_main()

        module.fail_json.assert_called_once()
        assert "py-pure-client" in module.fail_json.call_args[1]["msg"]
        mock_get_system.assert_not_called()

    @patch("plugins.modules.purefb_fs_junction.LooseVersion")
    @patch("plugins.modules.purefb_fs_junction.get_system")
    @patch("plugins.modules.purefb_fs_junction.AnsibleModule")
    @patch("plugins.modules.purefb_fs_junction.HAS_PYPURECLIENT", True)
    def test_main_absent_fails_when_read_fails(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """A failed GET with state=absent fails instead of reporting ok"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = _module(_base_params(state="absent", context="nosucharray"))
        mock_ansible_module.return_value = module
        blade = _blade(get_status=400, get_error=NOT_IN_FLEET)
        mock_get_system.return_value = blade

        _run_main()

        blade.get_file_system_junctions.assert_called_once_with(
            names=["projects-alpha"], context_names=["nosucharray"]
        )
        blade.delete_file_system_junctions.assert_not_called()
        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg="Array nosucharray named in context is not in the fleet. "
            "Error: Cannot find array in fleet"
        )

    @patch("plugins.modules.purefb_fs_junction.LooseVersion")
    @patch("plugins.modules.purefb_fs_junction.get_system")
    @patch("plugins.modules.purefb_fs_junction.AnsibleModule")
    @patch("plugins.modules.purefb_fs_junction.HAS_PYPURECLIENT", True)
    def test_main_present_fails_when_read_fails(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """A failed GET with state=present fails instead of creating"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = _module(_base_params())
        mock_ansible_module.return_value = module
        blade = _blade(get_status=500)
        mock_get_system.return_value = blade

        _run_main()

        blade.post_file_system_junctions.assert_not_called()
        blade.delete_file_system_junctions.assert_not_called()
        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once()
        assert (
            "Failed to read file system junction projects-alpha"
            in module.fail_json.call_args[1]["msg"]
        )

    # ---------------- realm-qualified file system names ----------------

    @patch("plugins.modules.purefb_fs_junction.LooseVersion")
    @patch("plugins.modules.purefb_fs_junction.Reference")
    @patch("plugins.modules.purefb_fs_junction.FileSystemJunction")
    @patch("plugins.modules.purefb_fs_junction.get_system")
    @patch("plugins.modules.purefb_fs_junction.AnsibleModule")
    @patch("plugins.modules.purefb_fs_junction.HAS_PYPURECLIENT", True)
    def test_main_realm_create_reports_the_same_names_as_check_mode(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_fsj,
        mock_reference,
        mock_loose_version,
    ):
        """A real run qualifies the bare references the array returns"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        params = _base_params(
            name="realm1::projects-alpha",
            origin_fs="realm1::projects",
            destination_fs="realm1::alpha",
        )
        blade = _blade()
        blade.post_file_system_junctions.return_value.items = [
            _junction(name="realm1::projects-alpha")
        ]
        mock_get_system.return_value = blade

        check = _module(dict(params), check_mode=True)
        mock_ansible_module.return_value = check
        _run_main()
        blade.post_file_system_junctions.assert_not_called()

        real = _module(dict(params))
        mock_ansible_module.return_value = real
        _run_main()

        blade.post_file_system_junctions.assert_called_once_with(
            names=["realm1::projects-alpha"],
            origin_file_system_names=["realm1::projects"],
            file_system_junction=mock_fsj.return_value,
            use_existing_directory=False,
        )
        mock_reference.assert_called_once_with(name="realm1::alpha")
        check_facts = check.exit_json.call_args[1]["junction"]
        real_facts = real.exit_json.call_args[1]["junction"]
        assert real_facts == {
            "name": "realm1::projects-alpha",
            "origin_fs": "realm1::projects",
            "destination_fs": "realm1::alpha",
            "path": "/alpha",
            "status": "CONNECTED",
        }
        assert dict(real_facts, status=None) == check_facts

    @patch("plugins.modules.purefb_fs_junction.LooseVersion")
    @patch("plugins.modules.purefb_fs_junction.Reference")
    @patch("plugins.modules.purefb_fs_junction.FileSystemJunction")
    @patch("plugins.modules.purefb_fs_junction.get_system")
    @patch("plugins.modules.purefb_fs_junction.AnsibleModule")
    @patch("plugins.modules.purefb_fs_junction.HAS_PYPURECLIENT", True)
    def test_main_realm_recreate_reports_qualified_names(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_fsj,
        mock_reference,
        mock_loose_version,
    ):
        """A destination-only recreate in a realm keeps the directory and
        reports the realm-qualified file systems"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = _module(
            _base_params(
                name="realm1::projects-alpha",
                origin_fs="realm1::projects",
                destination_fs="realm1::beta",
                recreate=True,
            )
        )
        mock_ansible_module.return_value = module
        blade = _blade(existing=_junction(name="realm1::projects-alpha"))
        blade.post_file_system_junctions.return_value.items = [
            _junction(name="realm1::projects-alpha", dest="beta")
        ]
        mock_get_system.return_value = blade

        _run_main()

        blade.delete_file_system_junctions.assert_called_once_with(
            names=["realm1::projects-alpha"]
        )
        post_kwargs = blade.post_file_system_junctions.call_args[1]
        assert post_kwargs["use_existing_directory"] is True
        assert module.exit_json.call_args[1]["changed"] is True
        facts = module.exit_json.call_args[1]["junction"]
        assert facts["origin_fs"] == "realm1::projects"
        assert facts["destination_fs"] == "realm1::beta"

    # ---------------- leaf name taken in another scope ----------------

    @patch("plugins.modules.purefb_fs_junction.LooseVersion")
    @patch("plugins.modules.purefb_fs_junction.get_system")
    @patch("plugins.modules.purefb_fs_junction.AnsibleModule")
    @patch("plugins.modules.purefb_fs_junction.HAS_PYPURECLIENT", True)
    def test_main_create_check_mode_predicts_a_name_held_in_another_scope(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """Check mode fails, naming the junction that holds the leaf name"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        cases = [
            # requested junction and file system realm, junction in the way
            ("projects-alpha", "", "realm1::projects-alpha"),
            ("realm1::projects-alpha", "realm1::", "projects-alpha"),
            ("realm2::projects-alpha", "realm2::", "realm1::projects-alpha"),
        ]
        for name, prefix, holder in cases:
            module = _module(
                _base_params(
                    name=name,
                    origin_fs=prefix + "projects",
                    destination_fs=prefix + "alpha",
                ),
                check_mode=True,
            )
            mock_ansible_module.return_value = module
            blade = _blade(holders=[_junction(name=holder)])
            mock_get_system.return_value = blade

            _run_main()

            blade.post_file_system_junctions.assert_not_called()
            module.exit_json.assert_not_called()
            module.fail_json.assert_called_once_with(
                msg=(
                    "File system junction {0} cannot be created because "
                    "junction {1} already uses the name projects-alpha. A "
                    "junction name must be unique across the array and all "
                    "of its realms."
                ).format(name, holder)
            )

        # a failed search, or one that only finds the requested name, does
        # not stand in the way of the create
        for blade in (_blade(holders_status=400), _blade(holders=[_junction()])):
            module = _module(_base_params(), check_mode=True)
            mock_ansible_module.return_value = module
            mock_get_system.return_value = blade

            _run_main()

            module.fail_json.assert_not_called()
            assert module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_fs_junction.get_error_message")
    @patch("plugins.modules.purefb_fs_junction.LooseVersion")
    @patch("plugins.modules.purefb_fs_junction.Reference")
    @patch("plugins.modules.purefb_fs_junction.FileSystemJunction")
    @patch("plugins.modules.purefb_fs_junction.get_system")
    @patch("plugins.modules.purefb_fs_junction.AnsibleModule")
    @patch("plugins.modules.purefb_fs_junction.HAS_PYPURECLIENT", True)
    def test_main_create_explains_a_refused_name(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_fsj,
        mock_reference,
        mock_loose_version,
        mock_get_error_message,
    ):
        """A name the array refuses is explained; other refusals are relayed"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        plain = "Failed to create file system junction projects-alpha. Error: {0}"
        no_fs = "File system does not exist."
        cases = [
            # array error, junctions found by the search, its status,
            # number of lookups, expected message
            (
                NAME_REFUSED,
                [_junction(name="realm1::projects-alpha")],
                200,
                2,
                "File system junction projects-alpha cannot be created because "
                "junction realm1::projects-alpha already uses the name "
                "projects-alpha. A junction name must be unique across the "
                "array and all of its realms.",
            ),
            (
                NAME_REFUSED,
                [],
                200,
                2,
                plain.format(NAME_REFUSED)
                + ". No junction named projects-alpha is visible to this user, "
                "so the name is in use in another realm or at array level. A "
                "junction name must be unique across the array and all of its "
                "realms.",
            ),
            # the search failed, or the name was created meanwhile
            (NAME_REFUSED, [], 400, 2, plain.format(NAME_REFUSED)),
            (NAME_REFUSED, [_junction()], 200, 2, plain.format(NAME_REFUSED)),
            # another cause: no search, although the leaf name is also taken
            (
                no_fs,
                [_junction(name="realm1::projects-alpha")],
                200,
                1,
                plain.format(no_fs),
            ),
        ]
        for error, holders, holders_status, lookups, expected in cases:
            mock_get_error_message.return_value = error
            module = _module(_base_params())
            mock_ansible_module.return_value = module
            blade = _blade(holders=holders, holders_status=holders_status)
            blade.post_file_system_junctions.return_value = Mock(status_code=400)
            mock_get_system.return_value = blade

            _run_main()

            blade.post_file_system_junctions.assert_called_once()
            assert blade.get_file_system_junctions.call_count == lookups
            module.exit_json.assert_not_called()
            module.fail_json.assert_called_once_with(msg=expected)

    # ---------------- review repairs ----------------

    def test_same_fs_compares_inside_the_realm_of_the_junction(self):
        assert _same_fs("fs1", "fs1")
        assert _same_fs("realm1::fs1", "realm1::fs1")
        # the realm is the junction's, however the request spells its prefix
        assert _same_fs("realm1::fs1", "REALM1::fs1")
        assert not _same_fs("realm1::fs2", "realm1::fs1")
        assert not _same_fs("fs2", "fs1")
        assert not _same_fs(None, "fs1")
        assert not _same_fs("fs1", None)
        assert _same_fs(None, None)

    def test_name_holders_does_not_search_for_a_name_no_junction_can_have(self):
        """A wildcard or a quote never reaches the filter"""
        for name in ("proj*", "realm1::proj*", "it's", "two words", "realm1::"):
            module = Mock()
            module.params = _base_params(name=name)
            blade = _blade(holders=[_junction(name="projects-alpha")])

            assert _name_holders(module, blade) is None
            blade.get_file_system_junctions.assert_not_called()

    @patch("plugins.modules.purefb_fs_junction.LooseVersion")
    @patch("plugins.modules.purefb_fs_junction.get_system")
    @patch("plugins.modules.purefb_fs_junction.AnsibleModule")
    @patch("plugins.modules.purefb_fs_junction.HAS_PYPURECLIENT", True)
    def test_main_unchanged_when_the_realm_prefix_is_spelled_in_another_case(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """A junction the array returns under the stored spelling of its realm
        is not drift, so recreate does not delete it"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = _module(
            _base_params(
                name="REALM1::projects-alpha",
                origin_fs="REALM1::projects",
                destination_fs="REALM1::alpha",
                recreate=True,
            )
        )
        mock_ansible_module.return_value = module
        blade = _blade(existing=_junction(name="realm1::projects-alpha"))
        mock_get_system.return_value = blade

        _run_main()

        blade.delete_file_system_junctions.assert_not_called()
        blade.post_file_system_junctions.assert_not_called()
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False
        assert module.exit_json.call_args[1]["junction"] == {
            "name": "realm1::projects-alpha",
            "origin_fs": "realm1::projects",
            "destination_fs": "realm1::alpha",
            "path": "/alpha",
            "status": "CONNECTED",
        }

    @patch("plugins.modules.purefb_fs_junction.LooseVersion")
    @patch("plugins.modules.purefb_fs_junction.get_system")
    @patch("plugins.modules.purefb_fs_junction.AnsibleModule")
    @patch("plugins.modules.purefb_fs_junction.HAS_PYPURECLIENT", True)
    def test_main_drift_in_a_realm_spelled_in_another_case_is_still_drift(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """Only the realm prefix is exempt from the comparison"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = _module(
            _base_params(
                name="REALM1::projects-alpha",
                origin_fs="REALM1::projects",
                destination_fs="REALM1::beta",
            )
        )
        mock_ansible_module.return_value = module
        blade = _blade(existing=_junction(name="realm1::projects-alpha"))
        mock_get_system.return_value = blade

        _run_main()

        blade.delete_file_system_junctions.assert_not_called()
        blade.post_file_system_junctions.assert_not_called()
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "destination_fs realm1::alpha -> REALM1::beta" in msg
        assert "origin_fs" not in msg

    @patch("plugins.modules.purefb_fs_junction.LooseVersion")
    @patch("plugins.modules.purefb_fs_junction.Reference")
    @patch("plugins.modules.purefb_fs_junction.FileSystemJunction")
    @patch("plugins.modules.purefb_fs_junction.get_system")
    @patch("plugins.modules.purefb_fs_junction.AnsibleModule")
    @patch("plugins.modules.purefb_fs_junction.HAS_PYPURECLIENT", True)
    def test_main_create_asks_the_array_before_any_search(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_fsj,
        mock_reference,
        mock_loose_version,
    ):
        """A real run never refuses a name itself: a create the array accepts
        succeeds without the search of the other scopes"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = _module(_base_params())
        mock_ansible_module.return_value = module
        blade = _blade(holders=[_junction(name="realm1::projects-alpha")])
        mock_get_system.return_value = blade

        _run_main()

        blade.post_file_system_junctions.assert_called_once()
        blade.get_file_system_junctions.assert_called_once_with(
            names=["projects-alpha"]
        )
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_fs_junction.LooseVersion")
    @patch("plugins.modules.purefb_fs_junction.get_system")
    @patch("plugins.modules.purefb_fs_junction.AnsibleModule")
    @patch("plugins.modules.purefb_fs_junction.HAS_PYPURECLIENT", True)
    def test_main_create_check_mode_cannot_see_a_holder_outside_the_realm(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """A user limited to a realm gets an empty search, so check mode
        reports the create although the array would refuse the name"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = _module(
            _base_params(
                name="realm1::projects-alpha",
                origin_fs="realm1::projects",
                destination_fs="realm1::alpha",
            ),
            check_mode=True,
        )
        mock_ansible_module.return_value = module
        blade = _blade(holders=[])
        mock_get_system.return_value = blade

        _run_main()

        blade.post_file_system_junctions.assert_not_called()
        module.fail_json.assert_not_called()
        assert blade.get_file_system_junctions.call_count == 2
        assert module.exit_json.call_args[1]["changed"] is True

    # ---------------- names compared as the array does ----------------

    def test_same_name_ignores_case(self):
        assert _same_name("realm1", "REALM1")
        assert _same_name("", "")
        assert not _same_name("realm1", "realm2")
        assert not _same_name("realm1", "")

    def test_same_fs_ignores_the_case_of_a_file_system_name(self):
        assert _same_fs("fs1", "FS1")
        assert _same_fs("realm1::fs1", "REALM1::Fs1")
        assert _same_fs("realm1::FS1", "realm1::fs1")
        assert not _same_fs("fs1", "FS2")
        assert not _same_fs("realm1::fs1", "realm1::FS2")

    @patch("plugins.modules.purefb_fs_junction.LooseVersion")
    @patch("plugins.modules.purefb_fs_junction.get_system")
    @patch("plugins.modules.purefb_fs_junction.AnsibleModule")
    @patch("plugins.modules.purefb_fs_junction.HAS_PYPURECLIENT", True)
    def test_main_unchanged_when_a_file_system_is_spelled_in_another_case(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """The array resolves a file system name in any case to the same
        file system, so it is not drift: nothing fails without recreate and
        nothing is deleted and re-created with it, at array level and in a
        realm, in a real run and in check mode"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        cases = [
            # junction on the array, requested name, origin and destination
            (_junction(), "PROJECTS-ALPHA", "PROJECTS", "Alpha"),
            (
                _junction(name="realm1::projects-alpha"),
                "realm1::projects-alpha",
                "realm1::PROJECTS",
                "realm1::ALPHA",
            ),
            (
                _junction(name="realm1::projects-alpha"),
                "Realm1::Projects-Alpha",
                "REALM1::Projects",
                "realm1::alphA",
            ),
        ]
        for existing, name, origin, destination in cases:
            for recreate in (False, True):
                for check_mode in (False, True):
                    module = _module(
                        _base_params(
                            name=name,
                            origin_fs=origin,
                            destination_fs=destination,
                            recreate=recreate,
                        ),
                        check_mode=check_mode,
                    )
                    mock_ansible_module.return_value = module
                    blade = _blade(existing=existing)
                    mock_get_system.return_value = blade

                    _run_main()

                    blade.delete_file_system_junctions.assert_not_called()
                    blade.post_file_system_junctions.assert_not_called()
                    module.fail_json.assert_not_called()
                    result = module.exit_json.call_args[1]
                    assert result["changed"] is False
                    # the spelling the array stores is returned
                    prefix = "realm1::" if "::" in existing.name else ""
                    assert result["junction"] == {
                        "name": prefix + "projects-alpha",
                        "origin_fs": prefix + "projects",
                        "destination_fs": prefix + "alpha",
                        "path": "/alpha",
                        "status": "CONNECTED",
                    }

    @patch("plugins.modules.purefb_fs_junction.LooseVersion")
    @patch("plugins.modules.purefb_fs_junction.Reference")
    @patch("plugins.modules.purefb_fs_junction.FileSystemJunction")
    @patch("plugins.modules.purefb_fs_junction.get_system")
    @patch("plugins.modules.purefb_fs_junction.AnsibleModule")
    @patch("plugins.modules.purefb_fs_junction.HAS_PYPURECLIENT", True)
    def test_main_realm_prefixes_that_differ_only_in_case_are_one_realm(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_fsj,
        mock_reference,
        mock_loose_version,
    ):
        """The array accepts a realm prefix in any case, so the module does
        not refuse three names whose prefixes differ only in case; the names
        are sent as they were given"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = _module(
            _base_params(
                name="REALM1::projects-alpha",
                origin_fs="realm1::projects",
                destination_fs="Realm1::alpha",
            )
        )
        mock_ansible_module.return_value = module
        blade = _blade()
        blade.post_file_system_junctions.return_value.items = [
            _junction(name="realm1::projects-alpha")
        ]
        mock_get_system.return_value = blade

        _run_main()

        module.fail_json.assert_not_called()
        blade.post_file_system_junctions.assert_called_once()
        kwargs = blade.post_file_system_junctions.call_args[1]
        assert kwargs["names"] == ["REALM1::projects-alpha"]
        assert kwargs["origin_file_system_names"] == ["realm1::projects"]
        mock_reference.assert_called_once_with(name="Realm1::alpha")
        result = module.exit_json.call_args[1]
        assert result["changed"] is True
        assert result["junction"]["name"] == "realm1::projects-alpha"
        assert result["junction"]["origin_fs"] == "realm1::projects"
        assert result["junction"]["destination_fs"] == "realm1::alpha"

    @patch("plugins.modules.purefb_fs_junction.LooseVersion")
    @patch("plugins.modules.purefb_fs_junction.get_system")
    @patch("plugins.modules.purefb_fs_junction.AnsibleModule")
    @patch("plugins.modules.purefb_fs_junction.HAS_PYPURECLIENT", True)
    def test_main_realms_that_differ_in_more_than_case_are_still_refused(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        cases = [
            ("REALM1::projects-alpha", "realm1::projects", "realm2::alpha"),
            ("REALM2::projects-alpha", "realm1::projects", "Realm1::alpha"),
            ("projects-alpha", "realm1::projects", "REALM1::alpha"),
            ("realm1::projects-alpha", "projects", "alpha"),
        ]
        for name, origin, destination in cases:
            module = _module(
                _base_params(name=name, origin_fs=origin, destination_fs=destination)
            )
            mock_ansible_module.return_value = module
            blade = _blade()
            mock_get_system.return_value = blade

            _run_main()

            blade.post_file_system_junctions.assert_not_called()
            module.exit_json.assert_not_called()
            module.fail_json.assert_called_once()

    @patch("plugins.modules.purefb_fs_junction.get_error_message")
    @patch("plugins.modules.purefb_fs_junction.LooseVersion")
    @patch("plugins.modules.purefb_fs_junction.Reference")
    @patch("plugins.modules.purefb_fs_junction.FileSystemJunction")
    @patch("plugins.modules.purefb_fs_junction.get_system")
    @patch("plugins.modules.purefb_fs_junction.AnsibleModule")
    @patch("plugins.modules.purefb_fs_junction.HAS_PYPURECLIENT", True)
    def test_main_a_holder_spelled_in_another_case_is_named_as_it_is_stored(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_fsj,
        mock_reference,
        mock_loose_version,
        mock_get_error_message,
    ):
        """The search of the other scopes ignores case on the array, so the
        junction in the way may be spelled differently from the request; the
        message gives its stored name, in check mode and in a real run"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_get_error_message.return_value = NAME_REFUSED
        expected = (
            "File system junction PROJECTS-ALPHA cannot be created because "
            "junction realm1::projects-alpha already uses the name "
            "projects-alpha. A junction name must be unique across the array "
            "and all of its realms."
        )
        for check_mode in (True, False):
            module = _module(_base_params(name="PROJECTS-ALPHA"), check_mode=check_mode)
            mock_ansible_module.return_value = module
            blade = _blade(holders=[_junction(name="realm1::projects-alpha")])
            blade.post_file_system_junctions.return_value = Mock(status_code=400)
            mock_get_system.return_value = blade

            _run_main()

            module.exit_json.assert_not_called()
            module.fail_json.assert_called_once_with(msg=expected)

    @patch("plugins.modules.purefb_fs_junction.get_error_message")
    @patch("plugins.modules.purefb_fs_junction.LooseVersion")
    @patch("plugins.modules.purefb_fs_junction.Reference")
    @patch("plugins.modules.purefb_fs_junction.FileSystemJunction")
    @patch("plugins.modules.purefb_fs_junction.get_system")
    @patch("plugins.modules.purefb_fs_junction.AnsibleModule")
    @patch("plugins.modules.purefb_fs_junction.HAS_PYPURECLIENT", True)
    def test_main_the_requested_name_in_another_case_is_not_another_scope(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_fsj,
        mock_reference,
        mock_loose_version,
        mock_get_error_message,
    ):
        """A search that only finds the requested name, however it is
        spelled, found no junction of another scope: check mode reports the
        create and a refused create is relayed in the array's words"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_get_error_message.return_value = NAME_REFUSED

        module = _module(_base_params(name="Projects-Alpha"), check_mode=True)
        mock_ansible_module.return_value = module
        mock_get_system.return_value = _blade(holders=[_junction()])

        _run_main()

        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

        module = _module(_base_params(name="Projects-Alpha"))
        mock_ansible_module.return_value = module
        blade = _blade(holders=[_junction()])
        blade.post_file_system_junctions.return_value = Mock(status_code=400)
        mock_get_system.return_value = blade

        _run_main()

        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg="Failed to create file system junction Projects-Alpha. Error: "
            + NAME_REFUSED
        )

    # ---------------- the spelling the array stores ----------------

    def test_stored_realm_reads_the_origin_file_system(self):
        module = Mock()
        module.params = _base_params(origin_fs="REALM1::projects", context="member1")
        blade = Mock()
        stored = Mock(spec=["name"])
        stored.name = "realm1::projects"
        blade.get_file_systems.return_value = Mock(status_code=200, items=[stored])

        assert _stored_realm(module, blade) == "realm1"
        blade.get_file_systems.assert_called_once_with(
            names=["REALM1::projects"], context_names=["member1"]
        )

        blade.get_file_systems.return_value = Mock(status_code=200, items=[])
        assert _stored_realm(module, blade) is None
        blade.get_file_systems.return_value = Mock(status_code=400, items=[stored])
        assert _stored_realm(module, blade) is None

    @patch("plugins.modules.purefb_fs_junction.LooseVersion")
    @patch("plugins.modules.purefb_fs_junction.Reference")
    @patch("plugins.modules.purefb_fs_junction.FileSystemJunction")
    @patch("plugins.modules.purefb_fs_junction.get_system")
    @patch("plugins.modules.purefb_fs_junction.AnsibleModule")
    @patch("plugins.modules.purefb_fs_junction.HAS_PYPURECLIENT", True)
    def test_main_recreate_keeps_the_name_the_array_stores(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_fsj,
        mock_reference,
        mock_loose_version,
    ):
        """The array finds a junction under a name in any case but refuses
        a new junction whose realm prefix is not spelled as it stores the
        realm. A junction found under another spelling is therefore deleted
        and re-created under its stored name, never under the requested one,
        which would leave it deleted"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        params = dict(
            name="REALM1::Projects-Alpha",
            origin_fs="REALM1::projects",
            destination_fs="REALM1::beta",
            recreate=True,
        )

        module = _module(_base_params(**params), check_mode=True)
        mock_ansible_module.return_value = module
        blade = _blade(existing=_junction(name="realm1::projects-alpha"))
        mock_get_system.return_value = blade

        _run_main()

        blade.delete_file_system_junctions.assert_not_called()
        blade.post_file_system_junctions.assert_not_called()
        result = module.exit_json.call_args[1]
        assert result["changed"] is True
        assert result["junction"]["name"] == "realm1::projects-alpha"

        module = _module(_base_params(**params))
        mock_ansible_module.return_value = module
        blade = _blade(existing=_junction(name="realm1::projects-alpha"))
        blade.post_file_system_junctions.return_value.items = [
            _junction(name="realm1::projects-alpha", dest="beta")
        ]
        mock_get_system.return_value = blade

        _run_main()

        blade.delete_file_system_junctions.assert_called_once_with(
            names=["realm1::projects-alpha"]
        )
        blade.post_file_system_junctions.assert_called_once()
        kwargs = blade.post_file_system_junctions.call_args[1]
        assert kwargs["names"] == ["realm1::projects-alpha"]
        assert kwargs["origin_file_system_names"] == ["REALM1::projects"]
        # same origin and path: the directory left behind is reused
        assert kwargs["use_existing_directory"] is True
        module.fail_json.assert_not_called()
        result = module.exit_json.call_args[1]
        assert result["changed"] is True
        assert result["junction"]["name"] == "realm1::projects-alpha"
        assert result["junction"]["destination_fs"] == "realm1::beta"

    @patch("plugins.modules.purefb_fs_junction.get_error_message")
    @patch("plugins.modules.purefb_fs_junction.LooseVersion")
    @patch("plugins.modules.purefb_fs_junction.Reference")
    @patch("plugins.modules.purefb_fs_junction.FileSystemJunction")
    @patch("plugins.modules.purefb_fs_junction.get_system")
    @patch("plugins.modules.purefb_fs_junction.AnsibleModule")
    @patch("plugins.modules.purefb_fs_junction.HAS_PYPURECLIENT", True)
    def test_main_recreate_failure_names_the_stored_junction(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_fsj,
        mock_reference,
        mock_loose_version,
        mock_get_error_message,
    ):
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_get_error_message.return_value = "File system does not exist."
        module = _module(
            _base_params(name="PROJECTS-ALPHA", destination_fs="beta", recreate=True)
        )
        mock_ansible_module.return_value = module
        blade = _blade(existing=_junction())
        blade.post_file_system_junctions.return_value = Mock(status_code=400)
        mock_get_system.return_value = blade

        _run_main()

        blade.delete_file_system_junctions.assert_called_once_with(
            names=["projects-alpha"]
        )
        module.fail_json.assert_called_once_with(
            msg="File system junction projects-alpha was deleted but re-creating "
            "it failed. Error: File system does not exist."
        )

    @patch("plugins.modules.purefb_fs_junction.LooseVersion")
    @patch("plugins.modules.purefb_fs_junction.get_system")
    @patch("plugins.modules.purefb_fs_junction.AnsibleModule")
    @patch("plugins.modules.purefb_fs_junction.HAS_PYPURECLIENT", True)
    def test_main_absent_deletes_under_the_name_the_array_stores(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = _module(_base_params(name="REALM1::PROJECTS-ALPHA", state="absent"))
        mock_ansible_module.return_value = module
        blade = _blade(existing=_junction(name="realm1::projects-alpha"))
        mock_get_system.return_value = blade

        _run_main()

        blade.delete_file_system_junctions.assert_called_once_with(
            names=["realm1::projects-alpha"]
        )
        module.exit_json.assert_called_once_with(changed=True)

    @patch("plugins.modules.purefb_fs_junction.get_error_message")
    @patch("plugins.modules.purefb_fs_junction.LooseVersion")
    @patch("plugins.modules.purefb_fs_junction.Reference")
    @patch("plugins.modules.purefb_fs_junction.FileSystemJunction")
    @patch("plugins.modules.purefb_fs_junction.get_system")
    @patch("plugins.modules.purefb_fs_junction.AnsibleModule")
    @patch("plugins.modules.purefb_fs_junction.HAS_PYPURECLIENT", True)
    def test_main_create_explains_a_realm_prefix_the_array_stores_otherwise(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_fsj,
        mock_reference,
        mock_loose_version,
        mock_get_error_message,
    ):
        """The array refuses a new junction whose realm prefix is not in the
        spelling it stores, in words about the file systems. The module
        names the stored spelling when it differs from the request in case
        only, and relays the array's words in every other case"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        plain = "Failed to create file system junction {0}. Error: {1}"
        upper = dict(
            name="REALM1::projects-alpha",
            origin_fs="REALM1::projects",
            destination_fs="REALM1::alpha",
        )
        stored = dict(
            name="realm1::projects-alpha",
            origin_fs="realm1::projects",
            destination_fs="realm1::alpha",
        )
        cases = [
            # request, array error, stored origin name, status of its read,
            # reads of the file system, expected message
            (
                upper,
                REALM_REFUSED,
                "realm1::projects",
                200,
                1,
                plain.format(upper["name"], REALM_REFUSED)
                + ". The array stores the realm as realm1 and accepts only that "
                "spelling in the name of a new junction: use "
                "realm1::projects-alpha.",
            ),
            # the prefix is spelled as stored: the array's words stand
            (
                stored,
                REALM_REFUSED,
                "realm1::projects",
                200,
                1,
                plain.format(stored["name"], REALM_REFUSED),
            ),
            # the file system cannot be read or is not found
            (
                upper,
                REALM_REFUSED,
                "realm1::projects",
                400,
                1,
                plain.format(upper["name"], REALM_REFUSED),
            ),
            (
                upper,
                REALM_REFUSED,
                None,
                200,
                1,
                plain.format(upper["name"], REALM_REFUSED),
            ),
            # another cause: the file system is not read
            (
                upper,
                "File system does not exist.",
                "realm1::projects",
                200,
                0,
                plain.format(upper["name"], "File system does not exist."),
            ),
            # array level: no realm prefix to explain
            (
                {},
                REALM_REFUSED,
                "projects",
                200,
                0,
                plain.format("projects-alpha", REALM_REFUSED),
            ),
        ]
        for params, error, stored_name, status, reads, expected in cases:
            mock_get_error_message.return_value = error
            module = _module(_base_params(**params))
            mock_ansible_module.return_value = module
            blade = _blade()
            blade.post_file_system_junctions.return_value = Mock(status_code=400)
            origin = Mock(spec=["name"])
            origin.name = stored_name
            blade.get_file_systems.return_value = Mock(
                status_code=status, items=[origin] if stored_name else []
            )
            mock_get_system.return_value = blade

            _run_main()

            blade.post_file_system_junctions.assert_called_once()
            assert blade.get_file_systems.call_count == reads
            # the search of the other scopes is for a taken name only
            assert blade.get_file_system_junctions.call_count == 1
            module.exit_json.assert_not_called()
            module.fail_json.assert_called_once_with(msg=expected)


# ---------------- state=absent: what is not there is removed already ----------------


def _answer(items=None, status=200, message=None):
    """An answer of the array, with its message when it refuses."""
    answer = Mock()
    answer.status_code = status
    answer.items = list(items or [])
    answer.errors = [Mock(message=message)] if message else []
    return answer


def _error_message(response, default="Unknown error"):
    """The message module_utils.common.get_error_message takes from a response."""
    errors = list(response.errors or [])
    return errors[0].message if errors else default


def _array(*names):
    """A client whose junction read takes names as the array takes them.

    A comma separates names, * is a pattern, and letter case and the blanks
    around a name are ignored. A name that matches nothing is answered with
    no item, an empty one is refused.
    """
    blade = Mock()
    stored = [_junction(name=name) for name in names]

    def _get(**kwargs):
        wanted = [
            part.strip().lower()
            for name in kwargs["names"]
            for part in name.split(",")
            if part.strip()
        ]
        if not wanted:
            return _answer(status=400, message="Missing or invalid parameter.")
        return _answer(
            [
                junction
                for junction in stored
                if [w for w in wanted if fnmatch.fnmatchcase(junction.name.lower(), w)]
            ]
        )

    blade.get_file_system_junctions.side_effect = _get
    blade.delete_file_system_junctions.return_value = _answer()
    # the file systems of a task exist, unless a test says otherwise
    blade.get_file_systems.return_value = _answer([_file_system("projects")])
    return blade


def _file_system(name, destroyed=False):
    """A file system as the array returns it."""
    item = Mock(spec=["name", "destroyed"])
    item.name = name
    item.destroyed = destroyed
    return item


def _run(blade, check_mode=False, api_version="2.30", **params):
    """Run main() against a client and return the AnsibleModule mock."""
    module = _module(_base_params(**params), check_mode=check_mode)
    with patch(MOD + ".AnsibleModule", return_value=module), patch(
        MOD + ".HAS_PYPURECLIENT", True
    ), patch(MOD + ".get_system", return_value=blade) as get_system, patch(
        MOD + ".get_rest_api_version", return_value=api_version
    ), patch(
        MOD + ".LooseVersion", RealLooseVersion
    ), patch(
        MOD + ".get_error_message", _error_message
    ):
        _run_main()
    module.get_system = get_system
    return module


def _warning(label, value, reason):
    return "{0} {1!r} is not the name of one object: {2}. Nothing was removed.".format(
        label, value, reason
    )


class TestPurefbFsJunctionAbsent:
    """A removal of what is not there, or cannot be there, changes nothing"""

    def test_module_runs_with_the_name_helpers_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        assert (
            sys.modules[MOD].absent_unless_one_object_name
            is real_common.absent_unless_one_object_name
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "name, label, shown, reason",
        [
            ("junction1,junction2", "name", "junction1,junction2", LIST_OR_PATTERN),
            ("junction1,", "name", "junction1,", LIST_OR_PATTERN),
            (",junction1", "name", ",junction1", LIST_OR_PATTERN),
            ("junction1*", "name", "junction1*", LIST_OR_PATTERN),
            ("*", "name", "*", LIST_OR_PATTERN),
            ("", "name", "", EMPTY),
            ("  ", "name", "  ", EMPTY),
            ("junction1\njunction2", "name", "junction1\njunction2", CONTROL_CHARACTER),
            ("realm1::junction1,", "name", "junction1,", LIST_OR_PATTERN),
            ("realm1::junction*", "name", "junction*", LIST_OR_PATTERN),
            ("realm1::", "name", "", EMPTY),
            ("realm1::  ", "name", "  ", EMPTY),
            ("::junction1", "realm in name", "", EMPTY),
            ("realm*::junction1", "realm in name", "realm*", LIST_OR_PATTERN),
        ],
    )
    def test_name_of_no_junction_ends_the_removal_unchanged(
        self, check_mode, name, label, shown, reason
    ):
        """Nothing is read: the first junction of a list or pattern stays"""
        blade = _array("junction1", "junction2", "realm1::junction1")
        module = _run(blade, check_mode=check_mode, state="absent", name=name)

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once_with(_warning(label, shown, reason))
        module.get_system.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_only_a_removal_is_settled_by_its_name(self, check_mode):
        """state=present goes on to the array with such a name, as before"""
        blade = _array("junction1", "junction2")
        module = _run(
            blade,
            check_mode=check_mode,
            name="junction1,junction2",
            origin_fs="projects",
            destination_fs="alpha",
            path="/alpha",
        )

        module.warn.assert_not_called()
        module.get_system.assert_called_once()
        blade.get_file_system_junctions.assert_called_once_with(
            names=["junction1,junction2"]
        )
        blade.delete_file_system_junctions.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["junction9", "realm1::junction9", "realm9::j1"])
    def test_missing_junction_is_absent_without_a_warning(self, check_mode, name):
        blade = _array("junction1", "realm1::junction1")
        module = _run(blade, check_mode=check_mode, state="absent", name=name)

        module.exit_json.assert_called_once_with(changed=False)
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        blade.delete_file_system_junctions.assert_not_called()

    @pytest.mark.parametrize(
        "name, stored",
        [
            ("junction1", "junction1"),
            (" junction1 ", "junction1"),
            ("JUNCTION1", "junction1"),
            (" Realm1::Junction1 ", "realm1::junction1"),
        ],
    )
    def test_junction_is_deleted_under_the_name_the_array_stores(self, name, stored):
        """Blanks around the name and another letter case name the junction"""
        for check_mode in (True, False):
            blade = _array("junction1", "junction2", "realm1::junction1")
            module = _run(blade, check_mode=check_mode, state="absent", name=name)

            module.exit_json.assert_called_once_with(changed=True)
            module.warn.assert_not_called()
            blade.get_file_system_junctions.assert_called_once_with(names=[name])
            if check_mode:
                blade.delete_file_system_junctions.assert_not_called()
            else:
                blade.delete_file_system_junctions.assert_called_once_with(
                    names=[stored]
                )

    # ---------------- an array that is older than junctions ----------------

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("api_version", ["2.15", "2.24"])
    def test_absent_on_an_array_older_than_junctions_is_unchanged(
        self, check_mode, api_version
    ):
        """Such an array holds no junction: nothing is read or removed"""
        blade = _array()
        module = _run(
            blade,
            check_mode=check_mode,
            api_version=api_version,
            state="absent",
            name="junction1",
        )

        module.exit_json.assert_called_once_with(changed=False)
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_absent_with_context_on_an_older_array_still_fails(self, check_mode):
        """The junction would be on another array, which cannot be asked"""
        blade = _array()
        module = _run(
            blade,
            check_mode=check_mode,
            api_version="2.24",
            state="absent",
            name="junction1",
            context="array2",
        )

        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg="FlashBlade REST version not supported. "
            "Minimum version required: 2.25 (Purity//FB 4.8.0+)"
        )
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_present_on_an_array_older_than_junctions_still_fails(self, check_mode):
        blade = _array()
        module = _run(blade, check_mode=check_mode, api_version="2.24")

        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg="FlashBlade REST version not supported. "
            "Minimum version required: 2.25 (Purity//FB 4.8.0+)"
        )
        assert blade.mock_calls == []

    # ---------------- context ----------------

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("state", ["absent", "present"])
    def test_context_that_is_not_in_the_fleet_is_named(self, check_mode, state):
        """The failure stays, and says what is wrong with the task"""
        blade = _array("junction1")
        blade.get_file_system_junctions.side_effect = None
        blade.get_file_system_junctions.return_value = _answer(
            status=400, message=NOT_IN_FLEET
        )
        module = _run(
            blade,
            check_mode=check_mode,
            state=state,
            name="junction1",
            context="Array9",
        )

        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg="Array Array9 named in context is not in the fleet. "
            "Error: Cannot find array in fleet"
        )
        blade.get_file_system_junctions.assert_called_once_with(
            names=["junction1"], context_names=["Array9"]
        )
        blade.delete_file_system_junctions.assert_not_called()
        blade.post_file_system_junctions.assert_not_called()

    @pytest.mark.parametrize("state", ["absent", "present"])
    @pytest.mark.parametrize(
        "context, message",
        [("array2", "Operation not permitted."), ("", NOT_IN_FLEET)],
    )
    def test_read_refused_for_another_reason_keeps_its_message(
        self, state, context, message
    ):
        """Only a context the array does not find is reported as that"""
        blade = _array("junction1")
        blade.get_file_system_junctions.side_effect = None
        blade.get_file_system_junctions.return_value = _answer(
            status=403, message=message
        )
        module = _run(blade, state=state, name="junction1", context=context)

        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg="Failed to read file system junction junction1. "
            "Error: {0}".format(message)
        )
        blade.delete_file_system_junctions.assert_not_called()

    @pytest.mark.parametrize("context", ["array2", ""])
    @pytest.mark.parametrize(
        "params, writes",
        [
            (
                {"state": "absent", "name": "junction1"},
                ["delete_file_system_junctions"],
            ),
            (
                {"name": "junction1", "path": "/other", "recreate": True},
                ["delete_file_system_junctions", "post_file_system_junctions"],
            ),
            ({"name": "junction9"}, ["post_file_system_junctions"]),
        ],
    )
    def test_every_request_goes_to_the_array_of_the_context(
        self, context, params, writes
    ):
        """What is read on the array named in context is deleted and created
        there, and a task without a context names no array in any request"""
        blade = _array("junction1")
        blade.post_file_system_junctions.return_value = _answer(
            [_junction(name=params["name"])]
        )
        module = _run(blade, context=context, **params)

        module.fail_json.assert_not_called()
        requests = [call for call in blade.mock_calls if "." not in call[0]]
        assert [call[0] for call in requests if not call[0].startswith("get")] == writes
        for call in requests:
            if context:
                assert call[2]["context_names"] == [context], call
            else:
                assert "context_names" not in call[2], call


class TestPurefbFsJunctionRecreate:
    """recreate=true deletes only the junction the task names"""

    def test_module_runs_with_the_name_helpers_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        assert sys.modules[MOD].one_object_name is real_common.one_object_name

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "name, stored",
        [
            ("junction1,", "junction1"),
            (",junction1", "junction1"),
            ("junction1,junction9", "junction1"),
            ("junction9,junction1", "junction1"),
            ("junction2,junction1", "junction1"),
            ("junction*", "junction1"),
            ("*", "junction1"),
            ("realm1::junction*", "realm1::junction1"),
            ("realm1::junction1,", "realm1::junction1"),
        ],
    )
    def test_recreate_with_a_name_of_no_junction_deletes_nothing(
        self, check_mode, name, stored
    ):
        """The array answers a list or a pattern with a junction the task
        does not name: it is neither deleted nor created again"""
        blade = _array("junction1", "junction2", "realm1::junction1")
        realm = "realm1::" if "::" in name else ""
        module = _run(
            blade,
            check_mode=check_mode,
            name=name,
            origin_fs=realm + "projects",
            destination_fs=realm + "alpha",
            path="/other",
            recreate=True,
        )

        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg="File system junction {0} was returned for the name {1!r}, which "
            "is not the name of one junction: the array reads a comma as a "
            "separator of names and * as a pattern. Nothing was "
            "deleted.".format(stored, name)
        )
        blade.delete_file_system_junctions.assert_not_called()
        blade.post_file_system_junctions.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "name, stored",
        [
            ("junction1", "junction1"),
            (" JUNCTION1 ", "junction1"),
            ("realm1::junction1", "realm1::junction1"),
        ],
    )
    def test_recreate_of_the_junction_the_task_names_is_as_before(
        self, check_mode, name, stored
    ):
        blade = _array("junction1", "junction2", "realm1::junction1")
        blade.post_file_system_junctions.return_value = _answer(
            [_junction(name=stored, path="/other")]
        )
        realm = "realm1::" if "::" in name else ""
        module = _run(
            blade,
            check_mode=check_mode,
            name=name,
            origin_fs=realm + "projects",
            destination_fs=realm + "alpha",
            path="/other",
            recreate=True,
        )

        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True
        if check_mode:
            blade.delete_file_system_junctions.assert_not_called()
            blade.post_file_system_junctions.assert_not_called()
        else:
            blade.delete_file_system_junctions.assert_called_once_with(names=[stored])
            assert blade.post_file_system_junctions.call_args[1]["names"] == [stored]

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_present_with_such_a_name_is_otherwise_as_before(self, check_mode):
        """Only the deletion is refused: without drift the task reports the
        junction the array returned, and drift without recreate fails"""
        blade = _array("junction1", "junction2")
        module = _run(blade, check_mode=check_mode, name="junction1,junction2")

        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

        module = _run(
            blade, check_mode=check_mode, name="junction1,junction2", path="/other"
        )

        module.exit_json.assert_not_called()
        assert "set recreate=true" in module.fail_json.call_args[1]["msg"]
        blade.delete_file_system_junctions.assert_not_called()


NO_FILE_SYSTEM = "File system does not exist."
NOT_PERMITTED = "Operation not permitted."
# what the array can answer the read of a file system of a junction with,
# and how the task then fails ({0} Origin or Destination, {1} the option,
# {2} the name)
FILE_SYSTEM_ANSWERS = [
    (
        lambda name: _answer(status=400, message=NO_FILE_SYSTEM),
        "{0} file system {2} does not exist.",
    ),
    (lambda name: _answer([]), "{0} file system {2} does not exist."),
    (
        lambda name: _answer([_file_system(name, destroyed=True)]),
        "{0} file system {2} is destroyed. Recover it before using it in a junction.",
    ),
    (
        lambda name: _answer(status=403, message=NOT_PERMITTED),
        "Failed to read {3} file system {2}. Error: " + NOT_PERMITTED,
    ),
    (
        lambda name: _answer([_file_system("alpha"), _file_system("beta")]),
        "{1} {2} is not the name of one file system: the array answered it "
        "with 2 file systems.",
    ),
]
SIDES = [
    ("origin_fs", "Origin", "projects"),
    ("destination_fs", "Destination", "alpha"),
]


def _file_systems(blade, odd_name=None, odd_answer=None):
    """Make the read of a file system answer by name.

    Every name is a file system that exists, but odd_name, which is
    answered with what odd_answer returns for it.
    """

    def _get(**kwargs):
        name = kwargs["names"][0]
        if name == odd_name:
            return odd_answer(name)
        return _answer([_file_system(name)])

    blade.get_file_systems.side_effect = _get


def _requests(blade):
    return [request[0] for request in blade.mock_calls]


class TestFileSystemsOfAJunction:
    """What the array would refuse about the file systems of a junction is
    found where check mode would report a change it cannot predict, and
    before a junction is deleted to be created again."""

    # ---- a new junction

    @pytest.mark.parametrize("answer, message", FILE_SYSTEM_ANSWERS)
    @pytest.mark.parametrize("option, kind, name", SIDES)
    def test_check_mode_fails_for_a_file_system_that_cannot_be_used(
        self, option, kind, name, answer, message
    ):
        blade = _blade()
        _file_systems(blade, name, answer)
        module = _run(blade, check_mode=True)
        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg=message.format(kind, option, name, kind.lower())
        )
        blade.post_file_system_junctions.assert_not_called()
        blade.delete_file_system_junctions.assert_not_called()

    @pytest.mark.parametrize("context", ["", "array2"])
    def test_check_mode_reads_both_file_systems_of_a_new_junction(self, context):
        blade = _blade()
        _file_systems(blade)
        module = _run(blade, check_mode=True, context=context)
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True
        sent = {"context_names": ["array2"]} if context else {}
        assert blade.get_file_systems.call_args_list == [
            call(names=["projects"], **sent),
            call(names=["alpha"], **sent),
        ]
        blade.post_file_system_junctions.assert_not_called()

    @pytest.mark.parametrize("answer, message", FILE_SYSTEM_ANSWERS)
    @pytest.mark.parametrize("option, kind, name", SIDES)
    def test_real_run_leaves_a_new_junction_to_the_array_as_before(
        self, option, kind, name, answer, message
    ):
        """Unchanged: a real run reads no file system and sends the request,
        which the array answers."""
        blade = _blade()
        _file_systems(blade, name, answer)
        blade.post_file_system_junctions.return_value = _answer(
            status=400, message=NO_FILE_SYSTEM
        )
        module = _run(blade)
        module.fail_json.assert_called_once_with(
            msg="Failed to create file system junction projects-alpha. Error: "
            + NO_FILE_SYSTEM
        )
        blade.get_file_systems.assert_not_called()
        assert _requests(blade) == [
            "get_file_system_junctions",
            "post_file_system_junctions",
        ]

    def test_real_run_creates_a_junction_without_reading_its_file_systems(self):
        blade = _blade()
        module = _run(blade)
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True
        assert _requests(blade) == [
            "get_file_system_junctions",
            "post_file_system_junctions",
        ]

    # ---- a junction that is deleted and created again

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("answer, message", FILE_SYSTEM_ANSWERS)
    @pytest.mark.parametrize("option, kind, name", SIDES)
    def test_recreate_keeps_the_junction_when_a_file_system_cannot_be_used(
        self, option, kind, name, answer, message, check_mode
    ):
        """The junction used to be deleted before the array refused the new
        one, and check mode reported a change."""
        blade = _blade(existing=_junction(origin="old-origin", dest="old-dest"))
        _file_systems(blade, name, answer)
        module = _run(blade, check_mode=check_mode, recreate=True)
        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg=message.format(kind, option, name, kind.lower())
            + " File system junction projects-alpha was not deleted."
        )
        blade.delete_file_system_junctions.assert_not_called()
        blade.post_file_system_junctions.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("context", ["", "array2"])
    def test_recreate_reads_both_file_systems_before_it_deletes(
        self, context, check_mode
    ):
        blade = _blade(existing=_junction(path="/old"))
        _file_systems(blade)
        module = _run(blade, check_mode=check_mode, recreate=True, context=context)
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True
        sent = {"context_names": ["array2"]} if context else {}
        assert blade.get_file_systems.call_args_list == [
            call(names=["projects"], **sent),
            call(names=["alpha"], **sent),
        ]
        assert _requests(blade) == [
            "get_file_system_junctions",
            "get_file_systems",
            "get_file_systems",
        ] + (
            []
            if check_mode
            else ["delete_file_system_junctions", "post_file_system_junctions"]
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("recreate", [True, False])
    def test_junction_that_is_as_asked_reads_no_file_system(self, recreate, check_mode):
        """Unchanged: nothing is deleted, so nothing is read for it."""
        blade = _blade(existing=_junction())
        module = _run(blade, check_mode=check_mode, recreate=recreate)
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False
        assert _requests(blade) == ["get_file_system_junctions"]

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_drift_without_recreate_fails_as_before(self, check_mode):
        blade = _blade(existing=_junction(path="/old"))
        module = _run(blade, check_mode=check_mode)
        assert "set recreate=true" in module.fail_json.call_args[1]["msg"]
        assert _requests(blade) == ["get_file_system_junctions"]

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_removal_reads_no_file_system(self, check_mode):
        blade = _blade(existing=_junction())
        module = _run(blade, check_mode=check_mode, state="absent")
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        blade.get_file_systems.assert_not_called()

    def test_documentation_says_when_the_file_systems_are_read(self):
        text = " ".join(sys.modules[MOD].DOCUMENTATION.split())
        assert "are read before the junction is deleted" in text
        assert "Check mode fails for a new junction whose origin or destination" in text
