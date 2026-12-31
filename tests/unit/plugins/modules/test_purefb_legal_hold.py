# Copyright: (c) 2026, Everpure Ansible Team <pure-ansible-team@everpuredata.com>
# GNU General Public License v3.0+ (see COPYING.GPLv3 or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Unit tests for purefb_legal_hold module."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import sys
import multiprocessing
import ctypes
from unittest.mock import Mock, patch, MagicMock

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

from plugins.modules.purefb_legal_hold import (
    main,
    _check_realm,
    _get_hold,
    _get_held_entities,
    _get_entity,
    _leaf_name,
    _norm_path,
    _hold_dict,
    _entity_dict,
    _realm_of,
    _same_name,
    _same_scope,
)


def _base_params(**overrides):
    params = {
        "name": "case-42",
        "state": "present",
        "description": None,
        "file_system": None,
        "path": None,
        "recursive": False,
        "release": False,
    }
    params.update(overrides)
    return params


def _response(status_code=200, items=None):
    response = Mock()
    response.status_code = status_code
    response.items = items if items is not None else []
    response.errors = []
    return response


MISSING_HOLD = "Error on case-42: Legal Hold does not exist."


def _refused(message=None, status_code=400):
    """An answer of the array that is not 200, with its message if it has one."""
    response = Mock(spec=["status_code", "errors"])
    response.status_code = status_code
    response.errors = []
    if message is not None:
        error = Mock(spec=["message"])
        error.message = message
        response.errors = [error]
    return response


def _error_text(response, default="Unknown error"):
    """What get_error_message returns: the first message of an answer."""
    for error in getattr(response, "errors", None) or []:
        if getattr(error, "message", None):
            return error.message
    return default


@pytest.fixture(autouse=True)
def array_messages():
    """Stand in for get_error_message, which lives in the mocked module_utils."""
    with patch(
        "plugins.modules.purefb_legal_hold.get_error_message", side_effect=_error_text
    ):
        yield


def _hold(name="case-42", description="", realms=None):
    hold = Mock(spec=["name", "description", "realms"])
    hold.name = name
    hold.description = description
    hold.realms = realms or []
    return hold


def _entity(file_system="evidence", path="/case-42", status="applied"):
    fs_ref = Mock(spec=["name"])
    fs_ref.name = file_system
    hold_ref = Mock(spec=["name"])
    hold_ref.name = "case-42"
    entity = Mock(spec=["file_system", "legal_hold", "path", "status"])
    entity.file_system = fs_ref
    entity.legal_hold = hold_ref
    entity.path = path
    entity.status = status
    return entity


def _module(params, check_mode=False):
    module = Mock()
    module.exit_json = Mock(side_effect=SystemExit)
    module.fail_json = Mock(side_effect=SystemExit)
    module.params = params
    module.check_mode = check_mode
    return module


def _blade(hold=None, entities=None):
    blade = Mock()
    blade.get_versions.return_value.items = ["2.17", "2.30"]
    blade.get_file_systems.return_value = _response(200, [Mock()])
    # the array answers a name it does not have with an error that says so
    blade.get_legal_holds.return_value = (
        _response(200, [hold]) if hold is not None else _refused(MISSING_HOLD)
    )
    blade.get_legal_holds_held_entities.return_value = _response(200, entities or [])
    blade.post_legal_holds.return_value = _response(200)
    blade.patch_legal_holds.return_value = _response(200)
    blade.delete_legal_holds.return_value = _response(200)
    blade.post_legal_holds_held_entities.return_value = _response(200)
    blade.patch_legal_holds_held_entities.return_value = _response(200)
    return blade


def _run():
    try:
        main()
    except SystemExit:
        pass


class TestPurefbLegalHoldHelpers:
    """Helper-function unit tests."""

    def test_norm_path(self):
        assert _norm_path("/") == "/"
        assert _norm_path("//") == "/"
        assert _norm_path("/a/b/") == "/a/b"
        assert _norm_path("/a/b") == "/a/b"
        assert _norm_path(None) is None

    def test_get_hold_returns_first_item(self):
        module = Mock()
        module.params = _base_params()
        hold = _hold()
        blade = Mock()
        blade.get_legal_holds.return_value = _response(200, [hold])

        assert _get_hold(module, blade) is hold
        blade.get_legal_holds.assert_called_once_with(names=["case-42"])

    def test_get_hold_returns_none_when_missing(self):
        module = Mock()
        module.params = _base_params()
        blade = Mock()
        blade.get_legal_holds.return_value = _refused(MISSING_HOLD)

        assert _get_hold(module, blade) is None

    def test_get_hold_returns_none_when_empty(self):
        module = Mock()
        module.params = _base_params()
        blade = Mock()
        blade.get_legal_holds.return_value = _response(200, [])

        assert _get_hold(module, blade) is None

    def test_get_hold_fails_on_api_error(self):
        module = Mock()
        module.fail_json = Mock(side_effect=SystemExit)
        module.params = _base_params()
        blade = Mock()
        blade.get_legal_holds.return_value = _response(500)

        try:
            _get_hold(module, blade)
        except SystemExit:
            pass

        module.fail_json.assert_called_once()
        assert "Failed to read legal hold" in module.fail_json.call_args[1]["msg"]

    def test_get_held_entities_filters_by_file_system_and_path(self):
        module = Mock()
        module.params = _base_params()
        entity = _entity()
        blade = Mock()
        blade.get_legal_holds_held_entities.return_value = _response(200, [entity])

        assert _get_held_entities(module, blade, "evidence", "/case-42") == [entity]
        blade.get_legal_holds_held_entities.assert_called_once_with(
            names=["case-42"], file_system_names=["evidence"], paths=["/case-42"]
        )

    def test_get_held_entities_unfiltered(self):
        module = Mock()
        module.params = _base_params()
        blade = Mock()
        blade.get_legal_holds_held_entities.return_value = _response(200, [])

        assert _get_held_entities(module, blade) == []
        blade.get_legal_holds_held_entities.assert_called_once_with(names=["case-42"])

    def test_get_held_entities_fails_on_api_error(self):
        module = Mock()
        module.fail_json = Mock(side_effect=SystemExit)
        module.params = _base_params()
        blade = Mock()
        blade.get_legal_holds_held_entities.return_value = _response(400)

        try:
            _get_held_entities(module, blade, "ghost", "/")
        except SystemExit:
            pass

        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "Failed to read held entities for legal hold case-42 at ghost:/" in msg

    def test_get_entity_matches_exact_path_only(self):
        module = Mock()
        module.params = _base_params(file_system="evidence", path="/case-42/")
        wanted = _entity(path="/case-42")
        other = _entity(path="/case-42/sub")
        blade = Mock()
        blade.get_legal_holds_held_entities.return_value = _response(
            200, [other, wanted]
        )

        assert _get_entity(module, blade) is wanted

    def test_get_entity_returns_none_when_not_held(self):
        module = Mock()
        module.params = _base_params(file_system="evidence", path="/case-42")
        blade = Mock()
        blade.get_legal_holds_held_entities.return_value = _response(200, [])

        assert _get_entity(module, blade) is None

    def test_hold_and_entity_dicts(self):
        realm = Mock(spec=["name"])
        realm.name = "legal"
        hold = _hold(description="desc", realms=[realm])
        assert _hold_dict(hold) == {
            "name": "case-42",
            "description": "desc",
            "realms": ["legal"],
        }
        assert _entity_dict(_entity(status="applying")) == {
            "file_system": "evidence",
            "path": "/case-42",
            "status": "applying",
        }


class TestPurefbLegalHoldMain:
    """main() flows."""

    # ---------------- hold object: create / update / delete ----------------

    @patch("plugins.modules.purefb_legal_hold.LooseVersion")
    @patch("plugins.modules.purefb_legal_hold.LegalHold")
    @patch("plugins.modules.purefb_legal_hold.get_system")
    @patch("plugins.modules.purefb_legal_hold.AnsibleModule")
    @patch("plugins.modules.purefb_legal_hold.HAS_PYPURECLIENT", True)
    def test_create_hold_with_description(
        self, mock_ansible_module, mock_get_system, mock_legal_hold, mock_loose
    ):
        mock_loose.return_value.__gt__ = Mock(return_value=False)
        module = _module(_base_params(description="Litigation hold"))
        mock_ansible_module.return_value = module
        blade = _blade(hold=None)
        mock_get_system.return_value = blade

        _run()

        mock_legal_hold.assert_called_once_with(description="Litigation hold")
        blade.post_legal_holds.assert_called_once_with(
            names=["case-42"], hold=mock_legal_hold.return_value
        )
        result = module.exit_json.call_args[1]
        assert result["changed"] is True
        # the hold does not exist on the (mocked) array after the POST
        assert "legal_hold" not in result

    @patch("plugins.modules.purefb_legal_hold.LooseVersion")
    @patch("plugins.modules.purefb_legal_hold.LegalHold")
    @patch("plugins.modules.purefb_legal_hold.get_system")
    @patch("plugins.modules.purefb_legal_hold.AnsibleModule")
    @patch("plugins.modules.purefb_legal_hold.HAS_PYPURECLIENT", True)
    def test_create_hold_without_description(
        self, mock_ansible_module, mock_get_system, mock_legal_hold, mock_loose
    ):
        mock_loose.return_value.__gt__ = Mock(return_value=False)
        module = _module(_base_params())
        mock_ansible_module.return_value = module
        blade = _blade(hold=None)
        mock_get_system.return_value = blade

        _run()

        mock_legal_hold.assert_called_once_with()
        blade.post_legal_holds.assert_called_once()
        assert module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_legal_hold.LooseVersion")
    @patch("plugins.modules.purefb_legal_hold.get_system")
    @patch("plugins.modules.purefb_legal_hold.AnsibleModule")
    @patch("plugins.modules.purefb_legal_hold.HAS_PYPURECLIENT", True)
    def test_create_hold_check_mode(
        self, mock_ansible_module, mock_get_system, mock_loose
    ):
        mock_loose.return_value.__gt__ = Mock(return_value=False)
        module = _module(_base_params(description="x"), check_mode=True)
        mock_ansible_module.return_value = module
        blade = _blade(hold=None)
        mock_get_system.return_value = blade

        _run()

        blade.post_legal_holds.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_legal_hold.LooseVersion")
    @patch("plugins.modules.purefb_legal_hold.get_system")
    @patch("plugins.modules.purefb_legal_hold.AnsibleModule")
    @patch("plugins.modules.purefb_legal_hold.HAS_PYPURECLIENT", True)
    def test_create_hold_api_error(
        self, mock_ansible_module, mock_get_system, mock_loose
    ):
        mock_loose.return_value.__gt__ = Mock(return_value=False)
        module = _module(_base_params())
        mock_ansible_module.return_value = module
        blade = _blade(hold=None)
        blade.post_legal_holds.return_value = _response(400)
        mock_get_system.return_value = blade

        _run()

        module.fail_json.assert_called_once()
        assert "Failed to create legal hold" in module.fail_json.call_args[1]["msg"]
        module.exit_json.assert_not_called()

    @patch("plugins.modules.purefb_legal_hold.LooseVersion")
    @patch("plugins.modules.purefb_legal_hold.LegalHold")
    @patch("plugins.modules.purefb_legal_hold.get_system")
    @patch("plugins.modules.purefb_legal_hold.AnsibleModule")
    @patch("plugins.modules.purefb_legal_hold.HAS_PYPURECLIENT", True)
    def test_update_description(
        self, mock_ansible_module, mock_get_system, mock_legal_hold, mock_loose
    ):
        mock_loose.return_value.__gt__ = Mock(return_value=False)
        module = _module(_base_params(description="new text"))
        mock_ansible_module.return_value = module
        blade = _blade(hold=_hold(description="old text"))
        mock_get_system.return_value = blade

        _run()

        mock_legal_hold.assert_called_once_with(description="new text")
        blade.patch_legal_holds.assert_called_once_with(
            names=["case-42"], hold=mock_legal_hold.return_value
        )
        blade.post_legal_holds.assert_not_called()
        result = module.exit_json.call_args[1]
        assert result["changed"] is True
        assert result["legal_hold"]["name"] == "case-42"
        assert result["held_entities"] == []

    @patch("plugins.modules.purefb_legal_hold.LooseVersion")
    @patch("plugins.modules.purefb_legal_hold.get_system")
    @patch("plugins.modules.purefb_legal_hold.AnsibleModule")
    @patch("plugins.modules.purefb_legal_hold.HAS_PYPURECLIENT", True)
    def test_update_description_idempotent(
        self, mock_ansible_module, mock_get_system, mock_loose
    ):
        mock_loose.return_value.__gt__ = Mock(return_value=False)
        module = _module(_base_params(description="same"))
        mock_ansible_module.return_value = module
        blade = _blade(hold=_hold(description="same"))
        mock_get_system.return_value = blade

        _run()

        blade.patch_legal_holds.assert_not_called()
        blade.post_legal_holds.assert_not_called()
        result = module.exit_json.call_args[1]
        assert result["changed"] is False
        assert result["legal_hold"]["description"] == "same"

    @patch("plugins.modules.purefb_legal_hold.LooseVersion")
    @patch("plugins.modules.purefb_legal_hold.get_system")
    @patch("plugins.modules.purefb_legal_hold.AnsibleModule")
    @patch("plugins.modules.purefb_legal_hold.HAS_PYPURECLIENT", True)
    def test_update_without_description_is_noop(
        self, mock_ansible_module, mock_get_system, mock_loose
    ):
        mock_loose.return_value.__gt__ = Mock(return_value=False)
        module = _module(_base_params())
        mock_ansible_module.return_value = module
        blade = _blade(hold=_hold(description="keep me"))
        mock_get_system.return_value = blade

        _run()

        blade.patch_legal_holds.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    @patch("plugins.modules.purefb_legal_hold.LooseVersion")
    @patch("plugins.modules.purefb_legal_hold.get_system")
    @patch("plugins.modules.purefb_legal_hold.AnsibleModule")
    @patch("plugins.modules.purefb_legal_hold.HAS_PYPURECLIENT", True)
    def test_update_description_check_mode(
        self, mock_ansible_module, mock_get_system, mock_loose
    ):
        mock_loose.return_value.__gt__ = Mock(return_value=False)
        module = _module(_base_params(description="new"), check_mode=True)
        mock_ansible_module.return_value = module
        blade = _blade(hold=_hold(description="old"))
        mock_get_system.return_value = blade

        _run()

        blade.patch_legal_holds.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_legal_hold.LooseVersion")
    @patch("plugins.modules.purefb_legal_hold.get_system")
    @patch("plugins.modules.purefb_legal_hold.AnsibleModule")
    @patch("plugins.modules.purefb_legal_hold.HAS_PYPURECLIENT", True)
    def test_update_description_api_error(
        self, mock_ansible_module, mock_get_system, mock_loose
    ):
        mock_loose.return_value.__gt__ = Mock(return_value=False)
        module = _module(_base_params(description="new"))
        mock_ansible_module.return_value = module
        blade = _blade(hold=_hold(description="old"))
        blade.patch_legal_holds.return_value = _response(400)
        mock_get_system.return_value = blade

        _run()

        module.fail_json.assert_called_once()
        assert "Failed to update legal hold" in module.fail_json.call_args[1]["msg"]

    @patch("plugins.modules.purefb_legal_hold.LooseVersion")
    @patch("plugins.modules.purefb_legal_hold.get_system")
    @patch("plugins.modules.purefb_legal_hold.AnsibleModule")
    @patch("plugins.modules.purefb_legal_hold.HAS_PYPURECLIENT", True)
    def test_delete_hold(self, mock_ansible_module, mock_get_system, mock_loose):
        mock_loose.return_value.__gt__ = Mock(return_value=False)
        module = _module(_base_params(state="absent"))
        mock_ansible_module.return_value = module
        blade = _blade(hold=_hold())
        mock_get_system.return_value = blade

        _run()

        blade.get_legal_holds_held_entities.assert_called_once_with(names=["case-42"])
        blade.delete_legal_holds.assert_called_once_with(names=["case-42"])
        assert module.exit_json.call_args[1] == {"changed": True}

    @patch("plugins.modules.purefb_legal_hold.LooseVersion")
    @patch("plugins.modules.purefb_legal_hold.get_system")
    @patch("plugins.modules.purefb_legal_hold.AnsibleModule")
    @patch("plugins.modules.purefb_legal_hold.HAS_PYPURECLIENT", True)
    def test_delete_hold_refused_while_held(
        self, mock_ansible_module, mock_get_system, mock_loose
    ):
        mock_loose.return_value.__gt__ = Mock(return_value=False)
        module = _module(_base_params(state="absent"))
        mock_ansible_module.return_value = module
        blade = _blade(hold=_hold(), entities=[_entity(path="/case-42")])
        mock_get_system.return_value = blade

        _run()

        blade.delete_legal_holds.assert_not_called()
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "evidence:/case-42" in msg
        assert "Release" in msg

    @patch("plugins.modules.purefb_legal_hold.LooseVersion")
    @patch("plugins.modules.purefb_legal_hold.get_system")
    @patch("plugins.modules.purefb_legal_hold.AnsibleModule")
    @patch("plugins.modules.purefb_legal_hold.HAS_PYPURECLIENT", True)
    def test_delete_hold_check_mode(
        self, mock_ansible_module, mock_get_system, mock_loose
    ):
        mock_loose.return_value.__gt__ = Mock(return_value=False)
        module = _module(_base_params(state="absent"), check_mode=True)
        mock_ansible_module.return_value = module
        blade = _blade(hold=_hold())
        mock_get_system.return_value = blade

        _run()

        blade.delete_legal_holds.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_legal_hold.LooseVersion")
    @patch("plugins.modules.purefb_legal_hold.get_system")
    @patch("plugins.modules.purefb_legal_hold.AnsibleModule")
    @patch("plugins.modules.purefb_legal_hold.HAS_PYPURECLIENT", True)
    def test_delete_missing_hold_is_noop(
        self, mock_ansible_module, mock_get_system, mock_loose
    ):
        mock_loose.return_value.__gt__ = Mock(return_value=False)
        module = _module(_base_params(state="absent"))
        mock_ansible_module.return_value = module
        blade = _blade(hold=None)
        mock_get_system.return_value = blade

        _run()

        blade.delete_legal_holds.assert_not_called()
        blade.get_legal_holds_held_entities.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    @patch("plugins.modules.purefb_legal_hold.LooseVersion")
    @patch("plugins.modules.purefb_legal_hold.get_system")
    @patch("plugins.modules.purefb_legal_hold.AnsibleModule")
    @patch("plugins.modules.purefb_legal_hold.HAS_PYPURECLIENT", True)
    def test_delete_hold_api_error(
        self, mock_ansible_module, mock_get_system, mock_loose
    ):
        mock_loose.return_value.__gt__ = Mock(return_value=False)
        module = _module(_base_params(state="absent"))
        mock_ansible_module.return_value = module
        blade = _blade(hold=_hold())
        blade.delete_legal_holds.return_value = _response(400)
        mock_get_system.return_value = blade

        _run()

        module.fail_json.assert_called_once()
        assert "Failed to delete legal hold" in module.fail_json.call_args[1]["msg"]

    # ---------------- held entities: apply ----------------

    @patch("plugins.modules.purefb_legal_hold.LooseVersion")
    @patch("plugins.modules.purefb_legal_hold.get_system")
    @patch("plugins.modules.purefb_legal_hold.AnsibleModule")
    @patch("plugins.modules.purefb_legal_hold.HAS_PYPURECLIENT", True)
    def test_apply_entity_to_existing_hold(
        self, mock_ansible_module, mock_get_system, mock_loose
    ):
        mock_loose.return_value.__gt__ = Mock(return_value=False)
        module = _module(
            _base_params(file_system="evidence", path="/case-42", recursive=True)
        )
        mock_ansible_module.return_value = module
        blade = _blade(hold=_hold())
        mock_get_system.return_value = blade

        _run()

        blade.post_legal_holds.assert_not_called()
        blade.get_file_systems.assert_called_once_with(names=["evidence"])
        blade.post_legal_holds_held_entities.assert_called_once_with(
            names=["case-42"],
            file_system_names=["evidence"],
            paths=["/case-42"],
            recursive=True,
        )
        assert module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_legal_hold.LooseVersion")
    @patch("plugins.modules.purefb_legal_hold.LegalHold")
    @patch("plugins.modules.purefb_legal_hold.get_system")
    @patch("plugins.modules.purefb_legal_hold.AnsibleModule")
    @patch("plugins.modules.purefb_legal_hold.HAS_PYPURECLIENT", True)
    def test_apply_entity_creates_missing_hold_first(
        self, mock_ansible_module, mock_get_system, mock_legal_hold, mock_loose
    ):
        mock_loose.return_value.__gt__ = Mock(return_value=False)
        module = _module(
            _base_params(
                description="auto", file_system="evidence", path="/case-42/a.pdf"
            )
        )
        mock_ansible_module.return_value = module
        blade = _blade(hold=None)
        mock_get_system.return_value = blade

        _run()

        blade.get_file_systems.assert_called_once_with(names=["evidence"])
        mock_legal_hold.assert_called_once_with(description="auto")
        blade.post_legal_holds.assert_called_once()
        # no pre-check GET against a hold that does not exist yet
        blade.get_legal_holds_held_entities.assert_not_called()
        blade.post_legal_holds_held_entities.assert_called_once_with(
            names=["case-42"],
            file_system_names=["evidence"],
            paths=["/case-42/a.pdf"],
            recursive=False,
        )
        assert module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_legal_hold.LooseVersion")
    @patch("plugins.modules.purefb_legal_hold.get_system")
    @patch("plugins.modules.purefb_legal_hold.AnsibleModule")
    @patch("plugins.modules.purefb_legal_hold.HAS_PYPURECLIENT", True)
    def test_apply_entity_idempotent_when_applied(
        self, mock_ansible_module, mock_get_system, mock_loose
    ):
        mock_loose.return_value.__gt__ = Mock(return_value=False)
        module = _module(_base_params(file_system="evidence", path="/case-42"))
        mock_ansible_module.return_value = module
        blade = _blade(hold=_hold(), entities=[_entity(status="applied")])
        mock_get_system.return_value = blade

        _run()

        blade.post_legal_holds_held_entities.assert_not_called()
        result = module.exit_json.call_args[1]
        assert result["changed"] is False
        assert result["held_entities"] == [
            {"file_system": "evidence", "path": "/case-42", "status": "applied"}
        ]

    @patch("plugins.modules.purefb_legal_hold.LooseVersion")
    @patch("plugins.modules.purefb_legal_hold.get_system")
    @patch("plugins.modules.purefb_legal_hold.AnsibleModule")
    @patch("plugins.modules.purefb_legal_hold.HAS_PYPURECLIENT", True)
    def test_apply_entity_idempotent_while_applying(
        self, mock_ansible_module, mock_get_system, mock_loose
    ):
        mock_loose.return_value.__gt__ = Mock(return_value=False)
        module = _module(_base_params(file_system="evidence", path="/case-42"))
        mock_ansible_module.return_value = module
        blade = _blade(hold=_hold(), entities=[_entity(status="applying")])
        mock_get_system.return_value = blade

        _run()

        blade.post_legal_holds_held_entities.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    @patch("plugins.modules.purefb_legal_hold.LooseVersion")
    @patch("plugins.modules.purefb_legal_hold.get_system")
    @patch("plugins.modules.purefb_legal_hold.AnsibleModule")
    @patch("plugins.modules.purefb_legal_hold.HAS_PYPURECLIENT", True)
    def test_apply_entity_reapplies_while_releasing(
        self, mock_ansible_module, mock_get_system, mock_loose
    ):
        mock_loose.return_value.__gt__ = Mock(return_value=False)
        module = _module(_base_params(file_system="evidence", path="/case-42"))
        mock_ansible_module.return_value = module
        blade = _blade(hold=_hold(), entities=[_entity(status="releasing")])
        mock_get_system.return_value = blade

        _run()

        blade.post_legal_holds_held_entities.assert_called_once()
        assert module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_legal_hold.LooseVersion")
    @patch("plugins.modules.purefb_legal_hold.get_system")
    @patch("plugins.modules.purefb_legal_hold.AnsibleModule")
    @patch("plugins.modules.purefb_legal_hold.HAS_PYPURECLIENT", True)
    def test_apply_entity_check_mode(
        self, mock_ansible_module, mock_get_system, mock_loose
    ):
        mock_loose.return_value.__gt__ = Mock(return_value=False)
        module = _module(
            _base_params(file_system="evidence", path="/case-42"), check_mode=True
        )
        mock_ansible_module.return_value = module
        blade = _blade(hold=None)
        mock_get_system.return_value = blade

        _run()

        blade.get_file_systems.assert_called_once_with(names=["evidence"])
        blade.post_legal_holds.assert_not_called()
        blade.post_legal_holds_held_entities.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_legal_hold.LooseVersion")
    @patch("plugins.modules.purefb_legal_hold.get_system")
    @patch("plugins.modules.purefb_legal_hold.AnsibleModule")
    @patch("plugins.modules.purefb_legal_hold.HAS_PYPURECLIENT", True)
    def test_apply_entity_api_error(
        self, mock_ansible_module, mock_get_system, mock_loose
    ):
        mock_loose.return_value.__gt__ = Mock(return_value=False)
        module = _module(_base_params(file_system="evidence", path="/case-42"))
        mock_ansible_module.return_value = module
        blade = _blade(hold=_hold())
        blade.post_legal_holds_held_entities.return_value = _response(400)
        mock_get_system.return_value = blade

        _run()

        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "Failed to apply legal hold case-42 to evidence:/case-42" in msg

    @patch("plugins.modules.purefb_legal_hold.LooseVersion")
    @patch("plugins.modules.purefb_legal_hold.get_system")
    @patch("plugins.modules.purefb_legal_hold.AnsibleModule")
    @patch("plugins.modules.purefb_legal_hold.HAS_PYPURECLIENT", True)
    def test_apply_entity_fails_when_entity_query_rejected(
        self, mock_ansible_module, mock_get_system, mock_loose
    ):
        mock_loose.return_value.__gt__ = Mock(return_value=False)
        module = _module(_base_params(file_system="ghost", path="/"))
        mock_ansible_module.return_value = module
        blade = _blade(hold=_hold())
        blade.get_legal_holds_held_entities.return_value = _response(400)
        mock_get_system.return_value = blade

        _run()

        blade.get_file_systems.assert_called_once_with(names=["ghost"])
        blade.post_legal_holds_held_entities.assert_not_called()
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "Failed to read held entities for legal hold case-42 at ghost:/" in msg

    @patch("plugins.modules.purefb_legal_hold.LooseVersion")
    @patch("plugins.modules.purefb_legal_hold.get_system")
    @patch("plugins.modules.purefb_legal_hold.AnsibleModule")
    @patch("plugins.modules.purefb_legal_hold.HAS_PYPURECLIENT", True)
    def test_apply_entity_missing_file_system_does_not_create_hold(
        self, mock_ansible_module, mock_get_system, mock_loose
    ):
        mock_loose.return_value.__gt__ = Mock(return_value=False)
        module = _module(_base_params(file_system="ghost", path="/"))
        mock_ansible_module.return_value = module
        blade = _blade(hold=None)
        blade.get_file_systems.return_value = _response(400)
        mock_get_system.return_value = blade

        _run()

        blade.get_file_systems.assert_called_once_with(names=["ghost"])
        blade.post_legal_holds.assert_not_called()
        blade.post_legal_holds_held_entities.assert_not_called()
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "Failed to read file system ghost for legal hold case-42" in msg

    @patch("plugins.modules.purefb_legal_hold.LooseVersion")
    @patch("plugins.modules.purefb_legal_hold.get_system")
    @patch("plugins.modules.purefb_legal_hold.AnsibleModule")
    @patch("plugins.modules.purefb_legal_hold.HAS_PYPURECLIENT", True)
    def test_apply_entity_existing_hold_missing_file_system(
        self, mock_ansible_module, mock_get_system, mock_loose
    ):
        mock_loose.return_value.__gt__ = Mock(return_value=False)
        module = _module(_base_params(file_system="ghost", path="/"))
        mock_ansible_module.return_value = module
        blade = _blade(hold=_hold())
        blade.get_file_systems.return_value = _response(400)
        mock_get_system.return_value = blade

        _run()

        blade.get_file_systems.assert_called_once_with(names=["ghost"])
        # the file system is validated before any held-entity read or write
        blade.get_legal_holds_held_entities.assert_not_called()
        blade.patch_legal_holds.assert_not_called()
        blade.post_legal_holds_held_entities.assert_not_called()
        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "Failed to read file system ghost for legal hold case-42" in msg
        assert "held entities" not in msg

    @patch("plugins.modules.purefb_legal_hold.LooseVersion")
    @patch("plugins.modules.purefb_legal_hold.get_system")
    @patch("plugins.modules.purefb_legal_hold.AnsibleModule")
    @patch("plugins.modules.purefb_legal_hold.HAS_PYPURECLIENT", True)
    def test_apply_entity_existing_hold_missing_file_system_check_mode(
        self, mock_ansible_module, mock_get_system, mock_loose
    ):
        mock_loose.return_value.__gt__ = Mock(return_value=False)
        module = _module(_base_params(file_system="ghost", path="/"), check_mode=True)
        mock_ansible_module.return_value = module
        blade = _blade(hold=_hold())
        blade.get_file_systems.return_value = _response(400)
        mock_get_system.return_value = blade

        _run()

        blade.get_file_systems.assert_called_once_with(names=["ghost"])
        blade.get_legal_holds_held_entities.assert_not_called()
        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "Failed to read file system ghost for legal hold case-42" in msg

    @patch("plugins.modules.purefb_legal_hold.LooseVersion")
    @patch("plugins.modules.purefb_legal_hold.get_system")
    @patch("plugins.modules.purefb_legal_hold.AnsibleModule")
    @patch("plugins.modules.purefb_legal_hold.HAS_PYPURECLIENT", True)
    def test_apply_entity_normalises_trailing_slash(
        self, mock_ansible_module, mock_get_system, mock_loose
    ):
        mock_loose.return_value.__gt__ = Mock(return_value=False)
        module = _module(
            _base_params(file_system="evidence", path="/case-42/", recursive=True)
        )
        mock_ansible_module.return_value = module
        blade = _blade(hold=_hold())
        mock_get_system.return_value = blade

        _run()

        blade.get_legal_holds_held_entities.assert_any_call(
            names=["case-42"], file_system_names=["evidence"], paths=["/case-42"]
        )
        blade.post_legal_holds_held_entities.assert_called_once_with(
            names=["case-42"],
            file_system_names=["evidence"],
            paths=["/case-42"],
            recursive=True,
        )
        assert module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_legal_hold.LooseVersion")
    @patch("plugins.modules.purefb_legal_hold.get_system")
    @patch("plugins.modules.purefb_legal_hold.AnsibleModule")
    @patch("plugins.modules.purefb_legal_hold.HAS_PYPURECLIENT", True)
    def test_apply_entity_idempotent_with_trailing_slash(
        self, mock_ansible_module, mock_get_system, mock_loose
    ):
        mock_loose.return_value.__gt__ = Mock(return_value=False)
        module = _module(_base_params(file_system="evidence", path="/case-42/"))
        mock_ansible_module.return_value = module
        blade = _blade(hold=_hold(), entities=[_entity(status="applied")])
        mock_get_system.return_value = blade

        _run()

        blade.post_legal_holds_held_entities.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    # ---------------- held entities: release ----------------

    @patch("plugins.modules.purefb_legal_hold.LooseVersion")
    @patch("plugins.modules.purefb_legal_hold.get_system")
    @patch("plugins.modules.purefb_legal_hold.AnsibleModule")
    @patch("plugins.modules.purefb_legal_hold.HAS_PYPURECLIENT", True)
    def test_release_entity_normalises_trailing_slash(
        self, mock_ansible_module, mock_get_system, mock_loose
    ):
        mock_loose.return_value.__gt__ = Mock(return_value=False)
        module = _module(
            _base_params(file_system="evidence", path="/case-42/", release=True)
        )
        mock_ansible_module.return_value = module
        blade = _blade(hold=_hold(), entities=[_entity(status="applied")])
        mock_get_system.return_value = blade

        _run()

        blade.patch_legal_holds_held_entities.assert_called_once_with(
            names=["case-42"],
            file_system_names=["evidence"],
            paths=["/case-42"],
            released=True,
            recursive=False,
        )
        assert module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_legal_hold.LooseVersion")
    @patch("plugins.modules.purefb_legal_hold.get_system")
    @patch("plugins.modules.purefb_legal_hold.AnsibleModule")
    @patch("plugins.modules.purefb_legal_hold.HAS_PYPURECLIENT", True)
    def test_release_entity(self, mock_ansible_module, mock_get_system, mock_loose):
        mock_loose.return_value.__gt__ = Mock(return_value=False)
        module = _module(
            _base_params(
                file_system="evidence", path="/case-42", recursive=True, release=True
            )
        )
        mock_ansible_module.return_value = module
        blade = _blade(hold=_hold(), entities=[_entity(status="applied")])
        mock_get_system.return_value = blade

        _run()

        blade.patch_legal_holds_held_entities.assert_called_once_with(
            names=["case-42"],
            file_system_names=["evidence"],
            paths=["/case-42"],
            released=True,
            recursive=True,
        )
        blade.post_legal_holds_held_entities.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_legal_hold.LooseVersion")
    @patch("plugins.modules.purefb_legal_hold.get_system")
    @patch("plugins.modules.purefb_legal_hold.AnsibleModule")
    @patch("plugins.modules.purefb_legal_hold.HAS_PYPURECLIENT", True)
    def test_state_absent_with_path_releases(
        self, mock_ansible_module, mock_get_system, mock_loose
    ):
        mock_loose.return_value.__gt__ = Mock(return_value=False)
        module = _module(
            _base_params(state="absent", file_system="evidence", path="/case-42")
        )
        mock_ansible_module.return_value = module
        blade = _blade(hold=_hold(), entities=[_entity(status="applied")])
        mock_get_system.return_value = blade

        _run()

        blade.patch_legal_holds_held_entities.assert_called_once()
        blade.delete_legal_holds.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_legal_hold.LooseVersion")
    @patch("plugins.modules.purefb_legal_hold.get_system")
    @patch("plugins.modules.purefb_legal_hold.AnsibleModule")
    @patch("plugins.modules.purefb_legal_hold.HAS_PYPURECLIENT", True)
    def test_release_entity_idempotent_when_not_held(
        self, mock_ansible_module, mock_get_system, mock_loose
    ):
        mock_loose.return_value.__gt__ = Mock(return_value=False)
        module = _module(
            _base_params(file_system="evidence", path="/case-42", release=True)
        )
        mock_ansible_module.return_value = module
        blade = _blade(hold=_hold(), entities=[])
        mock_get_system.return_value = blade

        _run()

        blade.patch_legal_holds_held_entities.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    @patch("plugins.modules.purefb_legal_hold.LooseVersion")
    @patch("plugins.modules.purefb_legal_hold.get_system")
    @patch("plugins.modules.purefb_legal_hold.AnsibleModule")
    @patch("plugins.modules.purefb_legal_hold.HAS_PYPURECLIENT", True)
    def test_release_entity_idempotent_while_releasing(
        self, mock_ansible_module, mock_get_system, mock_loose
    ):
        mock_loose.return_value.__gt__ = Mock(return_value=False)
        module = _module(
            _base_params(file_system="evidence", path="/case-42", release=True)
        )
        mock_ansible_module.return_value = module
        blade = _blade(hold=_hold(), entities=[_entity(status="releasing")])
        mock_get_system.return_value = blade

        _run()

        blade.patch_legal_holds_held_entities.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    @patch("plugins.modules.purefb_legal_hold.LooseVersion")
    @patch("plugins.modules.purefb_legal_hold.get_system")
    @patch("plugins.modules.purefb_legal_hold.AnsibleModule")
    @patch("plugins.modules.purefb_legal_hold.HAS_PYPURECLIENT", True)
    def test_release_entity_missing_hold_is_noop(
        self, mock_ansible_module, mock_get_system, mock_loose
    ):
        mock_loose.return_value.__gt__ = Mock(return_value=False)
        module = _module(
            _base_params(file_system="evidence", path="/case-42", release=True)
        )
        mock_ansible_module.return_value = module
        blade = _blade(hold=None)
        mock_get_system.return_value = blade

        _run()

        blade.get_legal_holds_held_entities.assert_not_called()
        blade.patch_legal_holds_held_entities.assert_not_called()
        assert module.exit_json.call_args[1] == {"changed": False}

    @patch("plugins.modules.purefb_legal_hold.LooseVersion")
    @patch("plugins.modules.purefb_legal_hold.get_system")
    @patch("plugins.modules.purefb_legal_hold.AnsibleModule")
    @patch("plugins.modules.purefb_legal_hold.HAS_PYPURECLIENT", True)
    def test_release_entity_missing_file_system(
        self, mock_ansible_module, mock_get_system, mock_loose
    ):
        mock_loose.return_value.__gt__ = Mock(return_value=False)
        module = _module(_base_params(file_system="ghost", path="/", release=True))
        mock_ansible_module.return_value = module
        blade = _blade(hold=_hold())
        # the read of the path names the file system the array does not have
        blade.get_legal_holds_held_entities.side_effect = lambda **kwargs: (
            _refused("File system does not exist.")
            if "file_system_names" in kwargs
            else _response(200, [])
        )
        mock_get_system.return_value = blade

        _run()

        # a file system that does not exist holds no path: nothing to release
        blade.get_file_systems.assert_not_called()
        blade.get_legal_holds_held_entities.assert_any_call(
            names=["case-42"], file_system_names=["ghost"], paths=["/"]
        )
        blade.patch_legal_holds_held_entities.assert_not_called()
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    @patch("plugins.modules.purefb_legal_hold.LooseVersion")
    @patch("plugins.modules.purefb_legal_hold.get_system")
    @patch("plugins.modules.purefb_legal_hold.AnsibleModule")
    @patch("plugins.modules.purefb_legal_hold.HAS_PYPURECLIENT", True)
    def test_release_entity_missing_file_system_without_hold(
        self, mock_ansible_module, mock_get_system, mock_loose
    ):
        mock_loose.return_value.__gt__ = Mock(return_value=False)
        module = _module(_base_params(file_system="ghost", path="/", state="absent"))
        mock_ansible_module.return_value = module
        blade = _blade(hold=None)
        blade.get_file_systems.return_value = _refused("File system does not exist.")
        mock_get_system.return_value = blade

        _run()

        # there is no hold to release: the file system is not asked for
        blade.get_file_systems.assert_not_called()
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @patch("plugins.modules.purefb_legal_hold.LooseVersion")
    @patch("plugins.modules.purefb_legal_hold.get_system")
    @patch("plugins.modules.purefb_legal_hold.AnsibleModule")
    @patch("plugins.modules.purefb_legal_hold.HAS_PYPURECLIENT", True)
    def test_release_entity_check_mode(
        self, mock_ansible_module, mock_get_system, mock_loose
    ):
        mock_loose.return_value.__gt__ = Mock(return_value=False)
        module = _module(
            _base_params(file_system="evidence", path="/case-42", release=True),
            check_mode=True,
        )
        mock_ansible_module.return_value = module
        blade = _blade(hold=_hold(), entities=[_entity(status="applied")])
        mock_get_system.return_value = blade

        _run()

        blade.patch_legal_holds_held_entities.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_legal_hold.LooseVersion")
    @patch("plugins.modules.purefb_legal_hold.get_system")
    @patch("plugins.modules.purefb_legal_hold.AnsibleModule")
    @patch("plugins.modules.purefb_legal_hold.HAS_PYPURECLIENT", True)
    def test_release_entity_api_error(
        self, mock_ansible_module, mock_get_system, mock_loose
    ):
        mock_loose.return_value.__gt__ = Mock(return_value=False)
        module = _module(
            _base_params(file_system="evidence", path="/case-42", release=True)
        )
        mock_ansible_module.return_value = module
        blade = _blade(hold=_hold(), entities=[_entity(status="applied")])
        blade.patch_legal_holds_held_entities.return_value = _response(400)
        mock_get_system.return_value = blade

        _run()

        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "Failed to release legal hold case-42 from evidence:/case-42" in msg

    # ---------------- validation and gates ----------------

    @patch("plugins.modules.purefb_legal_hold.LooseVersion")
    @patch("plugins.modules.purefb_legal_hold.get_system")
    @patch("plugins.modules.purefb_legal_hold.AnsibleModule")
    @patch("plugins.modules.purefb_legal_hold.HAS_PYPURECLIENT", True)
    def test_fails_on_unsupported_api_version(
        self, mock_ansible_module, mock_get_system, mock_loose
    ):
        mock_loose.return_value.__gt__ = Mock(return_value=True)
        module = _module(_base_params())
        mock_ansible_module.return_value = module
        blade = _blade(hold=None)
        blade.get_versions.return_value.items = ["2.15", "2.16"]
        mock_get_system.return_value = blade

        _run()

        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "REST version not supported" in msg
        assert "2.17" in msg
        blade.get_legal_holds.assert_not_called()
        blade.post_legal_holds.assert_not_called()

    @patch("plugins.modules.purefb_legal_hold.LooseVersion")
    @patch("plugins.modules.purefb_legal_hold.get_system")
    @patch("plugins.modules.purefb_legal_hold.AnsibleModule")
    @patch("plugins.modules.purefb_legal_hold.HAS_PYPURECLIENT", False)
    def test_fails_without_sdk(self, mock_ansible_module, mock_get_system, mock_loose):
        mock_loose.return_value.__gt__ = Mock(return_value=False)
        module = _module(_base_params())
        mock_ansible_module.return_value = module

        _run()

        module.fail_json.assert_called_once()
        assert "py-pure-client" in module.fail_json.call_args[1]["msg"]
        mock_get_system.assert_not_called()

    @patch("plugins.modules.purefb_legal_hold.LooseVersion")
    @patch("plugins.modules.purefb_legal_hold.get_system")
    @patch("plugins.modules.purefb_legal_hold.AnsibleModule")
    @patch("plugins.modules.purefb_legal_hold.HAS_PYPURECLIENT", True)
    def test_name_too_long(self, mock_ansible_module, mock_get_system, mock_loose):
        mock_loose.return_value.__gt__ = Mock(return_value=False)
        module = _module(_base_params(name="h" * 64))
        mock_ansible_module.return_value = module

        _run()

        module.fail_json.assert_called_once()
        assert "63 characters" in module.fail_json.call_args[1]["msg"]
        mock_get_system.assert_not_called()

    @patch("plugins.modules.purefb_legal_hold.LooseVersion")
    @patch("plugins.modules.purefb_legal_hold.get_system")
    @patch("plugins.modules.purefb_legal_hold.AnsibleModule")
    @patch("plugins.modules.purefb_legal_hold.HAS_PYPURECLIENT", True)
    def test_description_too_long(
        self, mock_ansible_module, mock_get_system, mock_loose
    ):
        mock_loose.return_value.__gt__ = Mock(return_value=False)
        module = _module(_base_params(description="d" * 128))
        mock_ansible_module.return_value = module

        _run()

        module.fail_json.assert_called_once()
        assert "127 characters" in module.fail_json.call_args[1]["msg"]
        mock_get_system.assert_not_called()

    @patch("plugins.modules.purefb_legal_hold.LooseVersion")
    @patch("plugins.modules.purefb_legal_hold.get_system")
    @patch("plugins.modules.purefb_legal_hold.AnsibleModule")
    @patch("plugins.modules.purefb_legal_hold.HAS_PYPURECLIENT", True)
    def test_release_requires_path(
        self, mock_ansible_module, mock_get_system, mock_loose
    ):
        mock_loose.return_value.__gt__ = Mock(return_value=False)
        module = _module(_base_params(release=True))
        mock_ansible_module.return_value = module

        _run()

        module.fail_json.assert_called_once()
        assert "release=true requires" in module.fail_json.call_args[1]["msg"]
        mock_get_system.assert_not_called()

    @patch("plugins.modules.purefb_legal_hold.LooseVersion")
    @patch("plugins.modules.purefb_legal_hold.get_system")
    @patch("plugins.modules.purefb_legal_hold.AnsibleModule")
    @patch("plugins.modules.purefb_legal_hold.HAS_PYPURECLIENT", True)
    def test_relative_path_rejected(
        self, mock_ansible_module, mock_get_system, mock_loose
    ):
        mock_loose.return_value.__gt__ = Mock(return_value=False)
        module = _module(_base_params(file_system="evidence", path="case-42"))
        mock_ansible_module.return_value = module

        _run()

        module.fail_json.assert_called_once()
        assert "absolute" in module.fail_json.call_args[1]["msg"]
        mock_get_system.assert_not_called()

    @patch("plugins.modules.purefb_legal_hold.LooseVersion")
    @patch("plugins.modules.purefb_legal_hold.get_system")
    @patch("plugins.modules.purefb_legal_hold.AnsibleModule")
    @patch("plugins.modules.purefb_legal_hold.HAS_PYPURECLIENT", True)
    def test_argument_spec_constraints(
        self, mock_ansible_module, mock_get_system, mock_loose
    ):
        mock_loose.return_value.__gt__ = Mock(return_value=False)
        module = _module(_base_params())
        mock_ansible_module.return_value = module
        mock_get_system.return_value = _blade(hold=_hold())

        _run()

        kwargs = mock_ansible_module.call_args[1]
        assert kwargs["supports_check_mode"] is True
        assert kwargs["required_together"] == [["file_system", "path"]]


# ---------------- realm-qualified names ----------------

LONG_LEAF = "h" * 63
REALM_HOLD = "realm1::case-42"
REALM_FS = "realm1::evidence"
SCOPE_MSG = "must be in the same realm, or both outside a realm"
# (hold as given, file system as given, file system as the array reports it)
CASE_PAIRS = [
    ("case-42", "EVIDENCE", "evidence"),
    (REALM_HOLD, "REALM1::evidence", REALM_FS),
    (REALM_HOLD, "realm1::Evidence", REALM_FS),
    ("REALM1::CASE-42", REALM_FS, REALM_FS),
]


def _realm(name="realm1", destroyed=False):
    realm = Mock(spec=["name", "destroyed"])
    realm.name = name
    realm.destroyed = destroyed
    return realm


def _run_main(params, blade, check_mode=False, loose_gt=None):
    """Run main() against a mocked array; return the module and get_system mocks."""
    module = _module(params, check_mode=check_mode)
    get_system = Mock(return_value=blade)
    loose = MagicMock()
    loose.return_value.__gt__ = loose_gt or Mock(return_value=False)
    with patch.multiple(
        "plugins.modules.purefb_legal_hold",
        AnsibleModule=Mock(return_value=module),
        get_system=get_system,
        LooseVersion=loose,
        LegalHold=MagicMock(),
        HAS_PYPURECLIENT=True,
    ):
        _run()
    return module, get_system


def _check_realm_with(name, realms_response, loose_gt=False):
    """Call _check_realm for a hold name; return the module and blade mocks."""
    module = Mock()
    module.fail_json = Mock(side_effect=SystemExit)
    module.params = _base_params(name=name)
    blade = Mock()
    blade.get_realms.return_value = realms_response
    with patch("plugins.modules.purefb_legal_hold.LooseVersion") as loose:
        loose.return_value.__gt__ = Mock(return_value=loose_gt)
        try:
            _check_realm(module, blade, "2.30")
        except SystemExit:
            pass
    return module, blade


class TestPurefbLegalHoldRealmHelpers:
    """Helpers that split and validate realm::name."""

    def test_realm_of(self):
        assert _realm_of("realm1::case-42") == "realm1"
        assert _realm_of("realm1::evidence") == "realm1"
        assert _realm_of("case-42") is None
        assert _realm_of(None) is None
        # the array reads the realm from the first part of a longer name
        assert _realm_of("realm1::other::case-42") == "realm1"

    def test_leaf_name(self):
        assert _leaf_name("realm1::case-42") == "case-42"
        assert _leaf_name("case-42") == "case-42"
        assert _leaf_name("realm1::" + LONG_LEAF) == LONG_LEAF
        # the array reads the name from the last part of a longer name
        assert _leaf_name("realm1::other::case-42") == "case-42"

    def test_same_scope(self):
        assert _same_scope("realm1::case-42", "realm1::evidence") is True
        assert _same_scope("case-42", "evidence") is True
        assert _same_scope("realm1::case-42", "evidence") is False
        assert _same_scope("case-42", "realm1::evidence") is False
        assert _same_scope("realm1::case-42", "realm2::evidence") is False

    def test_same_scope_ignores_the_case_of_the_realm(self):
        # the array ignores the case of realm names
        assert _same_scope("REALM1::case-42", "realm1::evidence") is True

    def test_same_name_ignores_case(self):
        assert _same_name("evidence", "EVIDENCE") is True
        assert _same_name("realm1::evidence", "REALM1::Evidence") is True
        assert _same_name("evidence", "evidence2") is False
        assert _same_name(None, "evidence") is False

    def test_get_entity_ignores_the_case_of_the_file_system(self):
        # the array reports the file system as it was created, whatever
        # the case of the name in the request
        module = Mock()
        module.params = _base_params(
            name=REALM_HOLD, file_system="REALM1::Evidence", path="/case-42"
        )
        wanted = _entity(file_system=REALM_FS, path="/case-42")
        blade = Mock()
        blade.get_legal_holds_held_entities.return_value = _response(200, [wanted])

        assert _get_entity(module, blade) is wanted

    def test_get_entity_keeps_namesakes_apart(self):
        # same file system name outside the realm and inside it
        module = Mock()
        module.params = _base_params(file_system="evidence", path="/case-42")
        namesake = _entity(file_system=REALM_FS, path="/case-42")
        blade = Mock()
        blade.get_legal_holds_held_entities.return_value = _response(200, [namesake])

        assert _get_entity(module, blade) is None

    def test_check_realm_passes_for_a_live_realm(self):
        module, blade = _check_realm_with(REALM_HOLD, _response(200, [_realm()]))

        blade.get_realms.assert_called_once_with(names=["realm1"])
        module.fail_json.assert_not_called()

    def test_check_realm_fails_for_a_missing_realm(self):
        with patch(
            "plugins.modules.purefb_legal_hold.get_error_message",
            return_value="Realm does not exist.",
        ):
            module, blade = _check_realm_with("zznorealm::case-42", _response(400))

        blade.get_realms.assert_called_once_with(names=["zznorealm"])
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert (
            "Legal hold zznorealm::case-42 cannot be created in realm zznorealm" in msg
        )
        assert "Realm does not exist." in msg

    def test_check_realm_fails_for_a_realm_the_user_cannot_see(self):
        # a realm administrator reading another realm gets an empty list
        module, blade = _check_realm_with(REALM_HOLD, _response(200, []))

        module.fail_json.assert_called_once()
        assert "Realm does not exist." in module.fail_json.call_args[1]["msg"]

    def test_check_realm_fails_for_a_destroyed_realm(self):
        module, blade = _check_realm_with(
            REALM_HOLD, _response(200, [_realm(destroyed=True)])
        )

        module.fail_json.assert_called_once()
        assert "Realm has been destroyed." in module.fail_json.call_args[1]["msg"]

    def test_check_realm_leaves_other_answers_to_the_array(self):
        module, blade = _check_realm_with(REALM_HOLD, _response(403))

        blade.get_realms.assert_called_once_with(names=["realm1"])
        module.fail_json.assert_not_called()

    def test_check_realm_skips_a_name_outside_a_realm(self):
        module, blade = _check_realm_with("case-42", _response(400))

        blade.get_realms.assert_not_called()
        module.fail_json.assert_not_called()

    def test_check_realm_skips_rest_versions_without_realms(self):
        module, blade = _check_realm_with(REALM_HOLD, _response(400), loose_gt=True)

        blade.get_realms.assert_not_called()
        module.fail_json.assert_not_called()


class TestPurefbLegalHoldRealmMain:
    """main() flows with realm-qualified names."""

    # ---------------- name and description limits ----------------

    def test_name_length_counts_the_leaf_only(self):
        names = [
            "realm01::" + "h" * 56,  # 65 characters in all
            "realm1::" + LONG_LEAF,  # 71 characters in all
            "r" * 63 + "::" + LONG_LEAF,  # 128 characters in all
        ]
        for name in names:
            blade = _blade(hold=None)

            module, get_system = _run_main(_base_params(name=name), blade)

            module.fail_json.assert_not_called()
            blade.post_legal_holds.assert_called_once()
            assert blade.post_legal_holds.call_args[1]["names"] == [name]
            assert module.exit_json.call_args[1]["changed"] is True

    def test_leaf_name_too_long_in_a_realm(self):
        module, get_system = _run_main(
            _base_params(name="realm1::" + "h" * 64), _blade(hold=None)
        )

        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "63 characters" in msg
        assert "realm prefix" in msg
        get_system.assert_not_called()

    def test_empty_leaf_name_refused(self):
        # the array takes realm1:: for a hold named after the realm
        for name in ("", "realm1::", "::"):
            for check_mode in (False, True):
                blade = _blade(hold=None)

                module, get_system = _run_main(
                    _base_params(name=name), blade, check_mode=check_mode
                )

                module.fail_json.assert_called_once()
                msg = module.fail_json.call_args[1]["msg"]
                assert "1 to 63 characters" in msg
                assert "realm prefix" in msg
                module.exit_json.assert_not_called()
                get_system.assert_not_called()
                blade.post_legal_holds.assert_not_called()

    def test_one_character_leaf_name_is_sent(self):
        for name in ("h", "realm1::h"):
            blade = _blade(hold=None)

            module, get_system = _run_main(_base_params(name=name), blade)

            module.fail_json.assert_not_called()
            assert blade.post_legal_holds.call_args[1]["names"] == [name]

    def test_array_level_name_of_63_characters_is_sent(self):
        blade = _blade(hold=None)

        module, get_system = _run_main(_base_params(name=LONG_LEAF), blade)

        module.fail_json.assert_not_called()
        blade.post_legal_holds.assert_called_once()
        assert blade.post_legal_holds.call_args[1]["names"] == [LONG_LEAF]

    def test_description_of_127_characters_is_sent(self):
        blade = _blade(hold=_hold(name=REALM_HOLD, description="old"))

        module, get_system = _run_main(
            _base_params(name=REALM_HOLD, description="d" * 127), blade
        )

        module.fail_json.assert_not_called()
        blade.patch_legal_holds.assert_called_once()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_update_realm_hold_with_longest_leaf(self):
        name = "realm1::" + LONG_LEAF
        blade = _blade(hold=_hold(name=name, description="old"))

        module, get_system = _run_main(
            _base_params(name=name, description="new"), blade
        )

        module.fail_json.assert_not_called()
        blade.patch_legal_holds.assert_called_once()
        assert blade.patch_legal_holds.call_args[1]["names"] == [name]
        assert module.exit_json.call_args[1]["changed"] is True

    def test_delete_realm_hold_with_longest_leaf(self):
        name = "realm1::" + LONG_LEAF
        blade = _blade(hold=_hold(name=name))

        module, get_system = _run_main(_base_params(name=name, state="absent"), blade)

        module.fail_json.assert_not_called()
        blade.delete_legal_holds.assert_called_once_with(names=[name])
        module.exit_json.assert_called_once_with(changed=True)

    # ---------------- hold and file system in the same realm ----------------

    def test_apply_in_the_same_realm(self):
        name = "realm1::" + LONG_LEAF
        blade = _blade(hold=_hold(name=name))

        module, get_system = _run_main(
            _base_params(name=name, file_system=REALM_FS, path="/case-42"), blade
        )

        module.fail_json.assert_not_called()
        blade.get_file_systems.assert_called_once_with(names=[REALM_FS])
        blade.post_legal_holds_held_entities.assert_called_once_with(
            names=[name],
            file_system_names=[REALM_FS],
            paths=["/case-42"],
            recursive=False,
        )
        assert module.exit_json.call_args[1]["changed"] is True

    def test_apply_in_the_same_realm_is_idempotent(self):
        # the array reports the held file system under its realm::name
        blade = _blade(
            hold=_hold(name=REALM_HOLD),
            entities=[_entity(file_system=REALM_FS, path="/case-42")],
        )

        module, get_system = _run_main(
            _base_params(name=REALM_HOLD, file_system=REALM_FS, path="/case-42"),
            blade,
        )

        module.fail_json.assert_not_called()
        blade.post_legal_holds_held_entities.assert_not_called()
        result = module.exit_json.call_args[1]
        assert result["changed"] is False
        assert result["held_entities"][0]["file_system"] == REALM_FS

    def test_release_in_the_same_realm(self):
        blade = _blade(
            hold=_hold(name=REALM_HOLD),
            entities=[_entity(file_system=REALM_FS, path="/case-42")],
        )

        module, get_system = _run_main(
            _base_params(
                name=REALM_HOLD, file_system=REALM_FS, path="/case-42", release=True
            ),
            blade,
        )

        module.fail_json.assert_not_called()
        blade.patch_legal_holds_held_entities.assert_called_once_with(
            names=[REALM_HOLD],
            file_system_names=[REALM_FS],
            paths=["/case-42"],
            released=True,
            recursive=False,
        )
        assert module.exit_json.call_args[1]["changed"] is True

    # ---------------- names in another case than the array reports ----------------

    def test_apply_is_idempotent_whatever_the_case_of_the_names(self):
        for name, given, stored in CASE_PAIRS:
            for check_mode in (False, True):
                blade = _blade(
                    hold=_hold(name=name.lower()),
                    entities=[_entity(file_system=stored, path="/case-42")],
                )

                module, get_system = _run_main(
                    _base_params(name=name, file_system=given, path="/case-42"),
                    blade,
                    check_mode=check_mode,
                )

                module.fail_json.assert_not_called()
                blade.post_legal_holds_held_entities.assert_not_called()
                result = module.exit_json.call_args[1]
                assert result["changed"] is False
                assert result["held_entities"][0]["file_system"] == stored

    def test_release_finds_the_path_whatever_the_case_of_the_names(self):
        for name, given, stored in CASE_PAIRS:
            for how in ({"release": True}, {"state": "absent"}):
                blade = _blade(
                    hold=_hold(name=name.lower()),
                    entities=[_entity(file_system=stored, path="/case-42")],
                )

                module, get_system = _run_main(
                    _base_params(name=name, file_system=given, path="/case-42", **how),
                    blade,
                )

                # released under the names the array returned
                module.fail_json.assert_not_called()
                blade.patch_legal_holds_held_entities.assert_called_once_with(
                    names=[name.lower()],
                    file_system_names=[stored],
                    paths=["/case-42"],
                    released=True,
                    recursive=False,
                )
                assert module.exit_json.call_args[1]["changed"] is True

    def test_check_mode_release_whatever_the_case_of_the_names(self):
        for name, given, stored in CASE_PAIRS:
            blade = _blade(
                hold=_hold(name=name.lower()),
                entities=[_entity(file_system=stored, path="/case-42")],
            )

            module, get_system = _run_main(
                _base_params(
                    name=name, file_system=given, path="/case-42", release=True
                ),
                blade,
                check_mode=True,
            )

            module.fail_json.assert_not_called()
            blade.patch_legal_holds_held_entities.assert_not_called()
            assert module.exit_json.call_args[1]["changed"] is True

    def test_the_case_of_the_path_still_matters(self):
        blade = _blade(
            hold=_hold(), entities=[_entity(file_system="evidence", path="/Case-42")]
        )

        module, get_system = _run_main(
            _base_params(file_system="evidence", path="/case-42", release=True),
            blade,
        )

        module.fail_json.assert_not_called()
        blade.patch_legal_holds_held_entities.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    # ---------------- hold and file system in different scopes ----------------

    def test_apply_realm_hold_to_array_file_system_refused(self):
        blade = _blade(hold=_hold(name=REALM_HOLD))

        module, get_system = _run_main(
            _base_params(name=REALM_HOLD, file_system="evidence", path="/"), blade
        )

        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "Legal hold realm1::case-42 (in realm realm1)" in msg
        assert "file system evidence (outside a realm)" in msg
        assert SCOPE_MSG in msg
        get_system.assert_not_called()
        blade.post_legal_holds_held_entities.assert_not_called()

    def test_apply_array_hold_to_realm_file_system_refused(self):
        blade = _blade(hold=_hold())

        module, get_system = _run_main(
            _base_params(file_system=REALM_FS, path="/"), blade
        )

        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "Legal hold case-42 (outside a realm)" in msg
        assert "file system realm1::evidence (in realm realm1)" in msg
        assert SCOPE_MSG in msg
        get_system.assert_not_called()
        blade.post_legal_holds_held_entities.assert_not_called()

    def test_apply_across_two_realms_refused(self):
        blade = _blade(hold=_hold(name=REALM_HOLD))

        module, get_system = _run_main(
            _base_params(name=REALM_HOLD, file_system="realm2::evidence", path="/"),
            blade,
        )

        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "(in realm realm1)" in msg
        assert "(in realm realm2)" in msg
        assert SCOPE_MSG in msg
        get_system.assert_not_called()

    def test_scope_mismatch_refused_in_check_mode(self):
        pairs = [
            (REALM_HOLD, "evidence"),
            ("case-42", REALM_FS),
            (REALM_HOLD, "realm2::evidence"),
        ]
        for name, file_system in pairs:
            # the hold exists, or would be created by the apply
            for hold in (_hold(name=name), None):
                blade = _blade(hold=hold)

                module, get_system = _run_main(
                    _base_params(name=name, file_system=file_system, path="/"),
                    blade,
                    check_mode=True,
                )

                module.fail_json.assert_called_once()
                assert SCOPE_MSG in module.fail_json.call_args[1]["msg"]
                module.exit_json.assert_not_called()
                get_system.assert_not_called()

    def test_scope_mismatch_never_creates_the_hold(self):
        blade = _blade(hold=None)

        module, get_system = _run_main(
            _base_params(name=REALM_HOLD, file_system="evidence", path="/"), blade
        )

        module.fail_json.assert_called_once()
        assert SCOPE_MSG in module.fail_json.call_args[1]["msg"]
        blade.post_legal_holds.assert_not_called()
        blade.post_legal_holds_held_entities.assert_not_called()

    def test_release_scope_mismatch_is_no_change(self):
        # a hold is never applied to a file system of another scope
        blade = _blade(hold=_hold(name=REALM_HOLD))

        module, get_system = _run_main(
            _base_params(
                name=REALM_HOLD, file_system="evidence", path="/", release=True
            ),
            blade,
        )

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        get_system.assert_not_called()
        blade.patch_legal_holds_held_entities.assert_not_called()

    def test_state_absent_with_path_scope_mismatch_is_no_change(self):
        blade = _blade(hold=_hold())

        module, get_system = _run_main(
            _base_params(file_system=REALM_FS, path="/", state="absent"), blade
        )

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        get_system.assert_not_called()
        blade.delete_legal_holds.assert_not_called()

    def test_scope_is_not_checked_without_a_path(self):
        blade = _blade(hold=_hold(name=REALM_HOLD))

        module, get_system = _run_main(_base_params(name=REALM_HOLD), blade)

        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    # ---------------- check mode create in a realm ----------------

    def test_create_in_a_realm_sends_the_create_without_a_realm_lookup(self):
        blade = _blade(hold=None)
        blade.get_realms.return_value = _response(400)

        module, get_system = _run_main(_base_params(name=REALM_HOLD), blade)

        blade.get_realms.assert_not_called()
        module.fail_json.assert_not_called()
        blade.post_legal_holds.assert_called_once()
        assert blade.post_legal_holds.call_args[1]["names"] == [REALM_HOLD]
        assert module.exit_json.call_args[1]["changed"] is True

    def test_create_in_a_missing_realm_relays_the_array_answer(self):
        blade = _blade(hold=None)
        blade.post_legal_holds.return_value = _response(400)

        with patch(
            "plugins.modules.purefb_legal_hold.get_error_message",
            return_value="Realm does not exist.",
        ):
            module, get_system = _run_main(
                _base_params(name="zznorealm::case-42"), blade
            )

        blade.get_realms.assert_not_called()
        module.fail_json.assert_called_once()
        assert module.fail_json.call_args[1]["msg"] == (
            "Failed to create legal hold zznorealm::case-42. "
            "Error: Realm does not exist."
        )
        module.exit_json.assert_not_called()

    def test_check_mode_create_in_a_live_realm(self):
        blade = _blade(hold=None)
        blade.get_realms.return_value = _response(200, [_realm()])

        module, get_system = _run_main(
            _base_params(name=REALM_HOLD), blade, check_mode=True
        )

        blade.get_realms.assert_called_once_with(names=["realm1"])
        module.fail_json.assert_not_called()
        blade.post_legal_holds.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_check_mode_create_in_a_missing_realm_fails(self):
        blade = _blade(hold=None)
        blade.get_realms.return_value = _response(400)

        with patch(
            "plugins.modules.purefb_legal_hold.get_error_message",
            return_value="Realm does not exist.",
        ):
            module, get_system = _run_main(
                _base_params(name="zznorealm::case-42"), blade, check_mode=True
            )

        blade.get_realms.assert_called_once_with(names=["zznorealm"])
        module.fail_json.assert_called_once()
        assert module.fail_json.call_args[1]["msg"] == (
            "Legal hold zznorealm::case-42 cannot be created in realm zznorealm. "
            "Error: Realm does not exist."
        )
        module.exit_json.assert_not_called()
        blade.post_legal_holds.assert_not_called()

    def test_check_mode_create_in_a_destroyed_realm_fails(self):
        blade = _blade(hold=None)
        blade.get_realms.return_value = _response(200, [_realm(destroyed=True)])

        module, get_system = _run_main(
            _base_params(name=REALM_HOLD), blade, check_mode=True
        )

        module.fail_json.assert_called_once()
        assert "Realm has been destroyed." in module.fail_json.call_args[1]["msg"]
        module.exit_json.assert_not_called()
        blade.post_legal_holds.assert_not_called()

    def test_check_mode_create_in_a_realm_the_user_cannot_see_fails(self):
        blade = _blade(hold=None)
        blade.get_realms.return_value = _response(200, [])

        module, get_system = _run_main(
            _base_params(name=REALM_HOLD), blade, check_mode=True
        )

        module.fail_json.assert_called_once()
        assert "Realm does not exist." in module.fail_json.call_args[1]["msg"]
        module.exit_json.assert_not_called()

    def test_check_mode_create_is_not_blocked_when_the_realm_cannot_be_read(self):
        blade = _blade(hold=None)
        blade.get_realms.return_value = _response(403)

        module, get_system = _run_main(
            _base_params(name=REALM_HOLD), blade, check_mode=True
        )

        blade.get_realms.assert_called_once_with(names=["realm1"])
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_check_mode_create_skips_the_realm_lookup_before_rest_2_19(self):
        blade = _blade(hold=None)
        blade.get_realms.return_value = _response(400)

        # first comparison is the module's minimum version, second the realm gate
        module, get_system = _run_main(
            _base_params(name=REALM_HOLD),
            blade,
            check_mode=True,
            loose_gt=Mock(side_effect=[False, True]),
        )

        blade.get_realms.assert_not_called()
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_check_mode_create_outside_a_realm_skips_the_realm_lookup(self):
        blade = _blade(hold=None)
        blade.get_realms.return_value = _response(400)

        module, get_system = _run_main(_base_params(), blade, check_mode=True)

        blade.get_realms.assert_not_called()
        module.fail_json.assert_not_called()
        blade.post_legal_holds.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_check_mode_update_of_a_realm_hold_skips_the_realm_lookup(self):
        blade = _blade(hold=_hold(name=REALM_HOLD, description="old"))
        blade.get_realms.return_value = _response(400)

        module, get_system = _run_main(
            _base_params(name=REALM_HOLD, description="new"), blade, check_mode=True
        )

        blade.get_realms.assert_not_called()
        module.fail_json.assert_not_called()
        blade.patch_legal_holds.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_check_mode_apply_of_a_new_realm_hold_reads_the_realm(self):
        blade = _blade(hold=None)
        blade.get_realms.return_value = _response(200, [_realm()])

        module, get_system = _run_main(
            _base_params(name=REALM_HOLD, file_system=REALM_FS, path="/case-42"),
            blade,
            check_mode=True,
        )

        blade.get_file_systems.assert_called_once_with(names=[REALM_FS])
        blade.get_realms.assert_called_once_with(names=["realm1"])
        module.fail_json.assert_not_called()
        blade.post_legal_holds.assert_not_called()
        blade.post_legal_holds_held_entities.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_check_mode_apply_in_a_missing_realm_fails_on_the_file_system(self):
        # a file system named in a realm that does not exist cannot be read,
        # in check mode and in a real run alike
        for check_mode in (True, False):
            blade = _blade(hold=None)
            blade.get_file_systems.return_value = _response(400)
            blade.get_realms.return_value = _response(400)

            module, get_system = _run_main(
                _base_params(
                    name="zznorealm::case-42",
                    file_system="zznorealm::evidence",
                    path="/",
                ),
                blade,
                check_mode=check_mode,
            )

            module.fail_json.assert_called_once()
            assert "Failed to read file system" in module.fail_json.call_args[1]["msg"]
            blade.get_realms.assert_not_called()
            blade.post_legal_holds.assert_not_called()
            module.exit_json.assert_not_called()

    def test_release_of_a_missing_realm_hold_skips_the_realm_lookup(self):
        blade = _blade(hold=None)
        blade.get_realms.return_value = _response(400)

        module, get_system = _run_main(
            _base_params(name=REALM_HOLD, file_system=REALM_FS, path="/", release=True),
            blade,
            check_mode=True,
        )

        blade.get_realms.assert_not_called()
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)


# ---------------- a task that removes what is not there ----------------

MOD = "plugins.modules.purefb_legal_hold"
NO_NAME = (
    "{0} {1!r} is not the name of one object: the array reads a comma as a "
    "separator of names and * as a pattern. Nothing was removed."
)
EMPTY_NAME = (
    "{0} {1!r} is not the name of one object: it is empty. Nothing was removed."
)
MISSING_PATH = (
    "Can't list legal hold entities on the given path because the path does "
    "not exist."
)
# the three tasks that remove: the hold, and the hold from a path in two forms
REMOVALS = [
    {"state": "absent"},
    {"state": "absent", "file_system": "evidence", "path": "/case-42"},
    {"release": True, "file_system": "evidence", "path": "/case-42"},
]
RELEASES = REMOVALS[1:]
WRITES = (
    "post_legal_holds",
    "patch_legal_holds",
    "delete_legal_holds",
    "post_legal_holds_held_entities",
    "patch_legal_holds_held_entities",
)


def _written(blade):
    """Names of the changing requests a run sent."""
    return [call[0] for call in blade.method_calls if call[0] in WRITES]


def _held_on(blade, answer):
    """Answer the read of one path with answer, the read of the hold with
    no path: what the array holds is read again for the result."""
    blade.get_legal_holds_held_entities.side_effect = lambda **kwargs: (
        answer if "file_system_names" in kwargs else _response(200, [])
    )


class TestRemovalNamesOfNoObject:
    """A task that removes, state=absent or release=true, with a name that no
    legal hold or file system can have reports no change, with one warning,
    before the array is contacted."""

    def test_module_runs_with_the_name_helpers_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        helper = "absent_unless_one_object_name"
        assert getattr(sys.modules[MOD], helper) is getattr(real_common, helper)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("task", REMOVALS)
    @pytest.mark.parametrize(
        "name", ["case-42,case-43", "case-42,", ",case-42", "case-4*", "*"]
    )
    def test_list_or_pattern_as_name_ends_the_task_unchanged(
        self, name, task, check_mode
    ):
        """A pattern that fits one hold was read as that hold, and a name
        with a comma before or after it as the name without it."""
        blade = _blade(hold=_hold(), entities=[_entity()])
        module, get_system = _run_main(
            _base_params(name=name, **task), blade, check_mode=check_mode
        )
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once_with(NO_NAME.format("name", name))
        get_system.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("task", REMOVALS)
    @pytest.mark.parametrize(
        "name, option, shown",
        [
            ("", "name", ""),
            ("   ", "name", "   "),
            ("realm1::", "name", ""),
            ("realm1::  ", "name", "  "),
            ("::case-42", "the realm of name", ""),
            ("::", "the realm of name", ""),
        ],
    )
    def test_empty_name_or_part_of_it_ends_the_task_unchanged(
        self, name, option, shown, task, check_mode
    ):
        blade = _blade(hold=_hold(), entities=[_entity()])
        module, get_system = _run_main(
            _base_params(name=name, **task), blade, check_mode=check_mode
        )
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once_with(EMPTY_NAME.format(option, shown))
        get_system.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("how", [{"state": "absent"}, {"release": True}])
    @pytest.mark.parametrize(
        "file_system, option, said",
        [
            ("evidence,evidence2", "file_system", NO_NAME),
            ("evid*", "file_system", NO_NAME),
            ("evidence,", "file_system", NO_NAME),
            ("", "file_system", EMPTY_NAME),
            ("  ", "file_system", EMPTY_NAME),
        ],
    )
    def test_file_system_that_is_no_name_ends_the_task_unchanged(
        self, file_system, option, said, how, check_mode
    ):
        """The hold itself is kept: the task names a path to release."""
        blade = _blade(hold=_hold(), entities=[_entity()])
        module, get_system = _run_main(
            _base_params(file_system=file_system, path="/case-42", **how),
            blade,
            check_mode=check_mode,
        )
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once_with(said.format(option, file_system))
        get_system.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("how", [{"state": "absent"}, {"release": True}])
    @pytest.mark.parametrize(
        "file_system, option",
        [("realm1::", "file_system"), ("::evidence", "the realm of file_system")],
    )
    def test_file_system_with_an_empty_part_ends_the_task_unchanged(
        self, file_system, option, how
    ):
        blade = _blade(hold=_hold(name=REALM_HOLD))
        module, get_system = _run_main(
            _base_params(name=REALM_HOLD, file_system=file_system, path="/", **how),
            blade,
        )
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once_with(EMPTY_NAME.format(option, ""))
        get_system.assert_not_called()

    @pytest.mark.parametrize("name", ["case-4*", "case-42,case-43"])
    def test_only_a_task_that_removes_is_settled_by_its_name(self, name):
        """A task that creates is left to the array, as before."""
        blade = _blade(hold=None)
        module, get_system = _run_main(_base_params(name=name), blade)
        module.warn.assert_not_called()
        get_system.assert_called_once()
        blade.post_legal_holds.assert_called_once()


class TestRemovalOfWhatCannotBeThere:
    """A task that removes reports no change, without a warning, where the
    task itself shows that there is nothing to remove. Values that a removal
    does not use are not judged."""

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("task", REMOVALS)
    @pytest.mark.parametrize("name", ["h" * 64, "realm1::" + "h" * 64])
    def test_name_longer_than_a_hold_can_have_is_no_change(
        self, name, task, check_mode
    ):
        blade = _blade(hold=_hold(name=name))
        params = _base_params(name=name, **task)
        if "::" in name and "file_system" in params:
            params["file_system"] = REALM_FS
        module, get_system = _run_main(params, blade, check_mode=check_mode)
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        get_system.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_description_is_not_judged_when_the_hold_is_deleted(self, check_mode):
        blade = _blade(hold=_hold())
        module, get_system = _run_main(
            _base_params(state="absent", description="d" * 128),
            blade,
            check_mode=check_mode,
        )
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        assert _written(blade) == ([] if check_mode else ["delete_legal_holds"])

    @pytest.mark.parametrize("task", RELEASES)
    def test_description_is_not_judged_when_a_path_is_released(self, task):
        blade = _blade(hold=_hold(), entities=[_entity()])
        module, get_system = _run_main(
            _base_params(description="d" * 128, **task), blade
        )
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True
        assert _written(blade) == ["patch_legal_holds_held_entities"]

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("how", [{"state": "absent"}, {"release": True}])
    @pytest.mark.parametrize("path", ["case-42", " /case-42", "['/case-42', '/b']"])
    def test_path_that_is_not_absolute_is_no_change(self, path, how, check_mode):
        """No such path is held, and the hold itself is kept."""
        blade = _blade(hold=_hold())
        module, get_system = _run_main(
            _base_params(file_system="evidence", path=path, **how),
            blade,
            check_mode=check_mode,
        )
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        get_system.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("how", [{"state": "absent"}, {"release": True}])
    @pytest.mark.parametrize("path", ["", "   "])
    def test_empty_path_ends_the_task_unchanged_and_keeps_the_hold(
        self, path, how, check_mode
    ):
        """An empty path is the path of nothing, not a task without a path:
        with state=absent the hold itself was deleted."""
        blade = _blade(hold=_hold())
        module, get_system = _run_main(
            _base_params(file_system="evidence", path=path, **how),
            blade,
            check_mode=check_mode,
        )
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once_with(EMPTY_NAME.format("path", path))
        get_system.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("path", ["", "   "])
    def test_empty_path_is_left_to_a_task_that_does_not_remove(self, path):
        """state=present without release manages the hold itself, as before."""
        blade = _blade(hold=None)
        module, get_system = _run_main(
            _base_params(file_system="evidence", path=path), blade
        )
        module.warn.assert_not_called()
        if path:
            assert module.fail_json.call_args[1]["msg"] == (
                "path must be absolute, starting with /"
            )
            assert blade.mock_calls == []
        else:
            module.fail_json.assert_not_called()
            assert _written(blade) == ["post_legal_holds"]

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("how", [{"state": "absent"}, {"release": True}])
    @pytest.mark.parametrize("path", ["/case-4*", "/*", "/a b/*.pdf"])
    def test_asterisk_is_a_character_of_a_path(self, path, how, check_mode):
        """A path is not an object name, and the array reads no pattern into
        it: it is released as the task gives it, and only when the array
        holds exactly that path."""
        blade = _blade(hold=_hold(), entities=[_entity(path=path)])
        module, get_system = _run_main(
            _base_params(file_system="evidence", path=path, **how),
            blade,
            check_mode=check_mode,
        )
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True
        if check_mode:
            assert _written(blade) == []
        else:
            blade.patch_legal_holds_held_entities.assert_called_once_with(
                names=["case-42"],
                file_system_names=["evidence"],
                paths=[path],
                released=True,
                recursive=False,
            )
            assert _written(blade) == ["patch_legal_holds_held_entities"]

    @pytest.mark.parametrize("how", [{"state": "absent"}, {"release": True}])
    @pytest.mark.parametrize(
        "path, held",
        [
            ("/case-42,/case-43", ["/case-42", "/case-43"]),
            ("/case-42,", ["/case-42"]),
            ("/case-42,/case-42", ["/case-42"]),
            ("/,/", ["/"]),
        ],
    )
    def test_comma_in_a_path_releases_nothing(self, path, held, how):
        """The array reads a comma in a path as a separator of paths and
        answers with the paths it holds of them. None of them is the path
        of the task, so nothing is released; the path is not judged as an
        object name either."""
        blade = _blade(hold=_hold(), entities=[_entity(path=item) for item in held])
        module, get_system = _run_main(
            _base_params(file_system="evidence", path=path, recursive=True, **how),
            blade,
        )
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        get_system.assert_called_once()
        blade.get_legal_holds_held_entities.assert_any_call(
            names=["case-42"],
            file_system_names=["evidence"],
            paths=[path.rstrip("/")],
        )
        assert module.exit_json.call_args[1]["changed"] is False
        assert _written(blade) == []

    @pytest.mark.parametrize("how", [{"state": "absent"}, {"release": True}])
    @pytest.mark.parametrize("path", ["/case-4*", "/*", "/case-42,/case-99"])
    def test_path_that_the_array_does_not_find_releases_nothing(self, path, how):
        """The path of one part of a list, or a pattern, that is not there."""
        blade = _blade(hold=_hold(), entities=[_entity()])
        _held_on(blade, _refused(MISSING_PATH))
        module, get_system = _run_main(
            _base_params(file_system="evidence", path=path, recursive=True, **how),
            blade,
        )
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False
        assert _written(blade) == []

    def test_release_without_a_path_still_fails(self):
        blade = _blade(hold=_hold())
        module, get_system = _run_main(_base_params(release=True), blade)
        assert module.fail_json.call_args[1]["msg"] == (
            "release=true requires file_system and path"
        )
        get_system.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("how", [{"state": "absent"}, {"release": True}])
    @pytest.mark.parametrize(
        "name, file_system",
        [
            (REALM_HOLD, "evidence"),
            ("case-42", REALM_FS),
            (REALM_HOLD, "realm2::evidence"),
        ],
    )
    def test_hold_and_file_system_of_two_scopes_is_no_change(
        self, name, file_system, how, check_mode
    ):
        """A hold is applied to a file system of its own realm only, so the
        path is not held."""
        blade = _blade(hold=_hold(name=name))
        module, get_system = _run_main(
            _base_params(name=name, file_system=file_system, path="/", **how),
            blade,
            check_mode=check_mode,
        )
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        get_system.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("task", REMOVALS)
    def test_array_without_legal_holds_is_no_change(self, task, check_mode):
        """An array older than legal holds has none to remove."""
        blade = _blade(hold=None)
        module, get_system = _run_main(
            _base_params(**task),
            blade,
            check_mode=check_mode,
            loose_gt=Mock(return_value=True),
        )
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        assert blade.mock_calls == []

    def test_array_without_legal_holds_still_fails_a_task_that_creates(self):
        blade = _blade(hold=None)
        module, get_system = _run_main(
            _base_params(), blade, loose_gt=Mock(return_value=True)
        )
        assert "REST version not supported" in module.fail_json.call_args[1]["msg"]
        assert blade.mock_calls == []


class TestReleaseOfWhatIsNotThere:
    """A release reports no change for a hold, a file system or a path that
    does not exist; a read that was refused still fails."""

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("task", RELEASES)
    def test_missing_hold_is_no_change_and_reads_nothing_else(self, task, check_mode):
        blade = _blade(hold=None)
        blade.get_file_systems.return_value = _refused("File system does not exist.")
        module, get_system = _run_main(
            _base_params(**task), blade, check_mode=check_mode
        )
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        blade.get_file_systems.assert_not_called()
        blade.get_legal_holds_held_entities.assert_not_called()
        assert _written(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("task", RELEASES)
    @pytest.mark.parametrize("message", ["File system does not exist.", MISSING_PATH])
    def test_missing_file_system_or_path_is_no_change(self, message, task, check_mode):
        blade = _blade(hold=_hold())
        _held_on(blade, _refused(message))
        module, get_system = _run_main(
            _base_params(**task), blade, check_mode=check_mode
        )
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        result = module.exit_json.call_args[1]
        assert result["changed"] is False
        assert result["legal_hold"]["name"] == "case-42"
        blade.get_file_systems.assert_not_called()
        assert _written(blade) == []

    @pytest.mark.parametrize("task", RELEASES)
    def test_refused_read_of_the_path_still_fails(self, task):
        blade = _blade(hold=_hold())
        _held_on(blade, _refused("Operation not permitted.", 403))
        module, get_system = _run_main(_base_params(**task), blade)
        assert module.fail_json.call_args[1]["msg"] == (
            "Failed to read held entities for legal hold case-42 at "
            "evidence:/case-42. Error: Operation not permitted."
        )
        module.exit_json.assert_not_called()
        assert _written(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_missing_path_still_fails_a_task_that_applies(self, check_mode):
        blade = _blade(hold=_hold())
        _held_on(blade, _refused(MISSING_PATH))
        module, get_system = _run_main(
            _base_params(file_system="evidence", path="/case-42"),
            blade,
            check_mode=check_mode,
        )
        assert module.fail_json.call_args[1]["msg"] == (
            "Failed to read held entities for legal hold case-42 at "
            "evidence:/case-42. Error: " + MISSING_PATH
        )
        assert _written(blade) == []

    def test_release_the_array_refuses_still_fails(self):
        blade = _blade(hold=_hold(), entities=[_entity()])
        blade.patch_legal_holds_held_entities.return_value = _refused(
            "Operation not permitted.", 403
        )
        module, get_system = _run_main(
            _base_params(file_system="evidence", path="/case-42", release=True), blade
        )
        assert module.fail_json.call_args[1]["msg"] == (
            "Failed to release legal hold case-42 from evidence:/case-42. "
            "Error: Operation not permitted."
        )


class TestHoldReadThatWasRefused:
    """Only the answer that the hold does not exist means absent. Any other
    answer with status 400 was taken for a hold that is not there."""

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("task", REMOVALS + [{}, {"description": "new"}])
    @pytest.mark.parametrize(
        "message, said",
        [
            ("Missing or invalid parameter.", "Missing or invalid parameter."),
            (None, "Unknown error"),
        ],
    )
    def test_another_answer_with_status_400_fails(
        self, message, said, task, check_mode
    ):
        blade = _blade(hold=None)
        blade.get_legal_holds.return_value = _refused(message)
        module, get_system = _run_main(
            _base_params(**task), blade, check_mode=check_mode
        )
        assert module.fail_json.call_args[1]["msg"] == (
            "Failed to read legal hold case-42. Error: " + said
        )
        module.exit_json.assert_not_called()
        assert _written(blade) == []

    @pytest.mark.parametrize(
        "message",
        [
            "Error on case-42: Legal Hold does not exist.",
            "Error on case-4*: Legal Hold was not found.",
        ],
    )
    def test_the_answers_for_a_missing_hold_mean_absent(self, message):
        module = _module(_base_params())
        blade = Mock()
        blade.get_legal_holds.return_value = _refused(message)
        assert _get_hold(module, blade) is None
        module.fail_json.assert_not_called()

    def test_hold_that_is_in_use_still_fails(self):
        """The removal is refused while a path is held, in check mode too."""
        for check_mode in (True, False):
            blade = _blade(hold=_hold(), entities=[_entity()])
            module, get_system = _run_main(
                _base_params(state="absent"), blade, check_mode=check_mode
            )
            assert "is still applied to 1 path(s): evidence:/case-42" in (
                module.fail_json.call_args[1]["msg"]
            )
            assert _written(blade) == []


class TestRemovalUnderTheStoredNames:
    """The array finds a name in any letter case and with blanks around it;
    what is removed is named as the array returned it."""

    @pytest.mark.parametrize("name", [" case-42 ", "CASE-42", "Case-42"])
    def test_hold_is_deleted_under_the_name_the_array_has(self, name):
        blade = _blade(hold=_hold(name="case-42"))
        module, get_system = _run_main(_base_params(name=name, state="absent"), blade)
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        blade.get_legal_holds.assert_called_once_with(names=[name.strip()])
        blade.delete_legal_holds.assert_called_once_with(names=["case-42"])
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("task", [{"state": "absent"}, {"release": True}])
    def test_path_is_released_under_the_names_the_array_has(self, task):
        blade = _blade(
            hold=_hold(name=REALM_HOLD),
            entities=[_entity(file_system=REALM_FS, path="/case-42")],
        )
        module, get_system = _run_main(
            _base_params(
                name="REALM1::Case-42",
                file_system=" Realm1::EVIDENCE ",
                path="/case-42/",
                recursive=True,
                **task
            ),
            blade,
        )
        module.fail_json.assert_not_called()
        blade.patch_legal_holds_held_entities.assert_called_once_with(
            names=[REALM_HOLD],
            file_system_names=[REALM_FS],
            paths=["/case-42"],
            released=True,
            recursive=True,
        )
        assert module.exit_json.call_args[1]["changed"] is True
