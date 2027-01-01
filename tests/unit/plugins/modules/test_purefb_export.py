# Copyright: (c) 2026, Pure Storage Ansible Team <pure-ansible-team@everpuredata.com>
# GNU General Public License v3.0+ (see COPYING.GPLv3 or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Unit tests for purefb_export module."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import importlib
import re
import sys
from unittest.mock import Mock, call, patch, MagicMock

import pytest

# Mock external dependencies before importing the module under test
sys.modules["pypureclient"] = MagicMock()
sys.modules["pypureclient.flashblade"] = MagicMock()
sys.modules["urllib3"] = MagicMock()
sys.modules["distro"] = MagicMock()
sys.modules["grp"] = MagicMock()
sys.modules["fcntl"] = MagicMock()
sys.modules["pwd"] = MagicMock()
sys.modules["syslog"] = MagicMock()
mock_termios = MagicMock()
mock_termios.TCSAFLUSH = 2
sys.modules["termios"] = mock_termios
sys.modules["tty"] = MagicMock()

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

from plugins.modules.purefb_export import (
    _warn_fs_policy_collision,
    _warn_type_transition,
    create_export,
    get_export,
    main,
)


class TestPurefbExport:
    """Test cases for purefb_export module."""

    # ==== helpers ====

    def _mk_module(self, **overrides):
        """Minimal AnsibleModule mock with the params purefb_export reads."""
        params = {
            "name": "exp1",
            "server": "_array_server",
            "filesystem": "fs1",
            "type": "NFS",
            "state": "present",
            "export_policy": None,
            "share_policy": None,
            "client_policy": None,
            "rename": None,
            "context": "",
        }
        params.update(overrides)
        module = Mock()
        module.check_mode = False
        module.params = params
        return module

    def _mk_fs(self, export_policy=None, share_policy=None, client_policy=None):
        """Mock filesystem carrying zero or more legacy FS-level policy refs."""
        fs = Mock()
        nfs = Mock()
        nfs.export_policy = None
        if export_policy:
            ep = Mock()
            ep.name = export_policy
            nfs.export_policy = ep
        smb = Mock()
        smb.share_policy = None
        smb.client_policy = None
        if share_policy:
            sp = Mock()
            sp.name = share_policy
            smb.share_policy = sp
        if client_policy:
            cp = Mock()
            cp.name = client_policy
            smb.client_policy = cp
        fs.nfs = nfs
        fs.smb = smb
        return fs

    # ==== _warn_fs_policy_collision ====

    def test_collision_helper_survives_iterator_res_items(self):
        """res.items in pypureclient is an ItemIterator - a single-pass
        generator. The helper must not consume it twice. Feeding iter([fs])
        instead of a plain list would blow up as IndexError under the old
        double-list() shape.
        """
        module = self._mk_module(export_policy="new_pol")
        blade = Mock()
        res = Mock()
        res.status_code = 200
        res.items = iter([self._mk_fs(export_policy="legacy_pol")])
        blade.get_file_systems.return_value = res

        _warn_fs_policy_collision(module, blade)

        assert module.warn.called
        assert "nfs.export_policy=legacy_pol" in module.warn.call_args[0][0]

    def test_collision_warns_for_smb_shadow_even_when_share_policy_omitted(self):
        """
        purefb_export for SMB always writes both client_policy and
        share_policy on create - defaulting to _smb_*_allow_everyone
        when the caller omits them. Any legacy FS-level smb.share_policy
        or smb.client_policy is silently shadowed by that default write.

        The helper must therefore warn on legacy SMB values regardless of
        whether the caller supplied the matching field. Under the old
        shape, this scenario (SMB, client_policy supplied, share_policy
        omitted, FS carries legacy share_policy) emitted no warning at
        all - operators lost strict share permissions to allow-everyone
        with no signal.
        """
        module = self._mk_module(type="SMB", client_policy="new_client_pol")
        # Deliberately no share_policy passed. FS carries a legacy
        # share_policy that would be shadowed by _smb_share_allow_everyone.
        blade = Mock()
        res = Mock()
        res.status_code = 200
        res.items = iter([self._mk_fs(share_policy="legacy_share_pol")])
        blade.get_file_systems.return_value = res

        _warn_fs_policy_collision(module, blade)

        warn_messages = [c.args[0] for c in module.warn.call_args_list]
        assert any(
            "smb.share_policy=legacy_share_pol" in msg for msg in warn_messages
        ), (
            "Expected a warning about the legacy FS-level share_policy that "
            "the SMB export default write is about to shadow. Got: {0}".format(
                warn_messages
            )
        )

    # ==== _warn_type_transition ====

    def test_type_transition_filter_targets_other_protocol(self):
        """When the caller asks for type=NFS, the transition-check filter
        must query for the SMB other-protocol export at the same address
        (and vice versa). Reusing the requested type here would silently
        disable the guard.
        """
        blade = Mock()
        res = Mock()
        res.status_code = 200
        res.total_item_count = 0
        res.items = []
        blade.get_file_system_exports.return_value = res

        _warn_type_transition(self._mk_module(type="NFS"), blade)
        assert (
            "policy_type='SMB'" in blade.get_file_system_exports.call_args[1]["filter"]
        )

        blade.reset_mock()
        blade.get_file_system_exports.return_value = res

        _warn_type_transition(self._mk_module(type="SMB"), blade)
        assert (
            "policy_type='NFS'" in blade.get_file_system_exports.call_args[1]["filter"]
        )

    # ==== create_export POST body ====

    @patch("plugins.modules.purefb_export.Reference")
    @patch("plugins.modules.purefb_export.FileSystemExportPost")
    def test_create_export_nfs_posts_expected_body(self, mock_post_obj, mock_ref):
        """NFS create must POST with member_names=[filesystem] and
        policy_names=[export_policy], and set export_name/server on the
        FileSystemExportPost body. Guards the wire shape of the create call.
        """
        module = self._mk_module(export_policy="nfs_pol1")
        blade = Mock()
        # No legacy FS-level policy - collision helper short-circuits harmlessly
        fs_res = Mock()
        fs_res.status_code = 200
        fs_res.items = iter([self._mk_fs()])
        blade.get_file_systems.return_value = fs_res
        post_res = Mock()
        post_res.status_code = 200
        blade.post_file_system_exports.return_value = post_res
        # exit_json raises SystemExit in real Ansible; catch to observe the POST
        module.exit_json.side_effect = SystemExit
        try:
            create_export(module, blade)
        except SystemExit:
            pass

        call_kwargs = blade.post_file_system_exports.call_args[1]
        assert call_kwargs["member_names"] == ["fs1"]
        assert call_kwargs["policy_names"] == ["nfs_pol1"]

        post_kwargs = mock_post_obj.call_args[1]
        assert post_kwargs["export_name"] == "exp1"
        # server was wrapped in a Reference(name=…) call
        mock_ref.assert_any_call(name="_array_server")

    def test_create_export_check_mode_makes_no_request(self):
        """In check mode no POST is made and the (undefined) response must
        not be inspected. The old shape raised NameError on ``res``.
        """
        module = self._mk_module(export_policy="nfs_pol1")
        module.check_mode = True
        blade = Mock()
        fs_res = Mock()
        fs_res.status_code = 200
        fs_res.items = iter([self._mk_fs()])
        blade.get_file_systems.return_value = fs_res
        module.exit_json.side_effect = SystemExit
        try:
            create_export(module, blade)
        except SystemExit:
            pass

        blade.post_file_system_exports.assert_not_called()
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)


# ==== main(): realms, checked reads and check mode ====

MOD = "plugins.modules.purefb_export"
SAME_REALM = (
    "SMB Share or NFS export policies for the export must belong to the same realm"
)
_FILTER = re.compile(
    "export_name='(.*)' and policy_type='(.*)' and member.name='(.*)'"
    " and server.name='(.*)'"
)
_TERM = re.compile(r"([a-z_.]+)='(.*)'\Z")
# the fields a filter can name, in the order of _FILTER, and how an export
# holds each of them
_FILTER_FIELDS = {
    "export_name": lambda export: export.export_name,
    "policy_type": lambda export: export.policy_type,
    "member.name": lambda export: export.member.name,
    "server.name": lambda export: export.server.name,
}


def _version(value):
    return tuple(int(part) for part in str(value).split("."))


def _message(res):
    """Stand-in for get_error_message, which lives in the mocked module_utils."""
    return res.errors[0].message


def _not_in_fleet(response, context):
    """context_not_in_fleet itself, which lives in the mocked module_utils."""
    common = importlib.import_module("plugins.module_utils.common")
    return common.context_not_in_fleet(response, context)


def _response(items=None):
    res = Mock()
    res.status_code = 200
    res.items = items if items is not None else []
    res.total_item_count = len(res.items)
    res.errors = []
    return res


def _error(message, status_code=400):
    res = Mock()
    res.status_code = status_code
    error = Mock(spec=["message"])
    error.message = message
    res.errors = [error]
    return res


def _named(name):
    """A server, file system or policy as the array returns it."""
    item = Mock(spec=["id", "name", "realms", "nfs", "smb"])
    item.id = "id-of-{0}".format(name)
    item.name = name
    realm = name.rpartition("::")[0]
    item.realms = [Mock(spec=["name"])] if realm else []
    if realm:
        item.realms[0].name = realm
    item.nfs = None
    item.smb = None
    return item


def _reference(name):
    ref = Mock(spec=["id", "name", "resource_type"])
    ref.id = "id-of-{0}".format(name) if name else None
    ref.name = name
    return ref


def _export(
    export_name="exp1",
    filesystem="fs1",
    server="_array_server",
    protocol="NFS",
    policy="nfs1",
    share_policy=None,
):
    """An export as the array returns it: every reference carries the realm."""
    export = Mock(
        spec=["name", "export_name", "policy_type", "member", "server", "policy"]
        + (["share_policy"] if protocol == "SMB" else [])
    )
    export.name = "{0}::{1}::{2}".format(server, protocol, export_name)
    export.export_name = export_name
    export.policy_type = protocol
    export.member = _reference(filesystem)
    export.server = _reference(server)
    export.policy = _reference(policy)
    if protocol == "SMB":
        export.share_policy = _reference(share_policy)
    return export


def _matches(value, wanted):
    """Match a name as the array does: without regard to case, * is a pattern."""
    pattern = ".*".join(re.escape(part) for part in wanted.split("*"))
    return re.match("(?:" + pattern + r")\Z", value, re.IGNORECASE) is not None


def _by_name(existing, missing, patterns=True):
    """Side effect for a GET by names, matched without regard to case.

    C(missing) is the array's message for a name it does not find; None
    stands for the empty list a realm-scoped administrator gets instead.
    The client joins the names with commas and the array splits them
    there, so one name that holds a comma is read as several names. The
    array ignores blanks around a name, and reads an asterisk as a pattern
    for file systems and policies, but not for servers.
    """

    def _get(names=None, **kwargs):
        if not names:
            return _response(items=list(existing))
        wanted = ",".join(names).lower().split(",")
        if [name for name in wanted if not name.strip()]:
            return _error("Missing or invalid parameter.")
        items = []
        for name in sorted(set(name.strip() for name in wanted)):
            found = [
                item
                for item in existing
                if (
                    _matches(item.name, name) if patterns else item.name.lower() == name
                )
            ]
            if missing and not found:
                return _error(missing)
            items.extend(found)
        return _response(items=items)

    return _get


def _terms(filter_string):
    """The (field, value) pairs of a filter that main() sends.

    The lookup of one export names all four fields; the lookups of the other
    exports of a file system, or of an export name, name three of them.
    """
    whole = _FILTER.match(filter_string)
    if whole:
        return list(zip(_FILTER_FIELDS, whole.groups()))
    return [_TERM.match(term).groups() for term in filter_string.split(" and ")]


def _exports_by_filter(exports):
    """Side effect for the export lookup: applies the filter main() sends.

    As the array does: without regard to case, and with * as a pattern. A
    quote ends the quoted text, so a filter with a quote left over is not
    read.
    """

    def _get(**kwargs):
        if kwargs["filter"].count("'") % 2:
            return _error("Syntax error in query.")
        wanted = _terms(kwargs["filter"])
        items = [
            export
            for export in exports
            if all(
                _matches(_FILTER_FIELDS[field](export), want) for field, want in wanted
            )
        ]
        return _response(items=items)

    return _get


FILE_SYSTEMS = ["fs1", "tenant1::fs1"]
SERVERS = ["_array_server", "srv1", "tenant1::srv1"]
NFS_POLICIES = ["nfs1", "nfs2", "tenant1::nfs1", "tenant1::nfs2"]
CLIENT_POLICIES = ["_smb_client_allow_everyone", "tenant1::client1"]
SHARE_POLICIES = ["_smb_share_allow_everyone", "share1", "tenant1::share1"]
# What the array answers for a server it does not find: its message, or None
# for the empty list of Purity//FB 4.5.17.
SERVER_MISSING = ["Server does not exist.", None]


def _blade(
    exports=None,
    fs_missing="File system does not exist.",
    server_missing="Server does not exist.",
):
    """A blade holding the same leaf names at array level and in realm tenant1.

    C(server_missing) is what the array answers for a server it does not
    find: its message, or None for the empty list that Purity//FB 4.5.17
    returns instead.
    """
    blade = Mock()
    blade.get_fleets.return_value = _response()
    blade.get_servers.side_effect = _by_name(
        [_named(name) for name in SERVERS], server_missing, patterns=False
    )
    blade.get_file_systems.side_effect = _by_name(
        [_named(name) for name in FILE_SYSTEMS], fs_missing
    )
    blade.get_nfs_export_policies.side_effect = _by_name(
        [_named(name) for name in NFS_POLICIES], "NFS export policy does not exist."
    )
    blade.get_smb_client_policies.side_effect = _by_name(
        [_named(name) for name in CLIENT_POLICIES], "SMB client policy does not exist."
    )
    blade.get_smb_share_policies.side_effect = _by_name(
        [_named(name) for name in SHARE_POLICIES], "SMB share policy does not exist."
    )
    blade.get_file_system_exports.side_effect = _exports_by_filter(exports or [])
    blade.post_file_system_exports.return_value = _response()
    blade.patch_file_system_exports.return_value = _response()
    blade.delete_file_system_exports.return_value = _response()
    return blade


def _run(blade, check_mode=False, api_version="2.30", **overrides):
    """Run main() and return (module, FileSystemExport mock, get_system mock)."""
    params = {
        "name": "exp1",
        "server": "_array_server",
        "filesystem": "fs1",
        "type": "NFS",
        "state": "present",
        "export_policy": None,
        "share_policy": None,
        "client_policy": None,
        "rename": None,
        "context": "",
    }
    params.update(overrides)
    module = Mock()
    module.params = params
    module.check_mode = check_mode
    module.exit_json = Mock(side_effect=SystemExit)
    module.fail_json = Mock(side_effect=SystemExit)
    with patch(MOD + ".AnsibleModule", return_value=module), patch(
        MOD + ".get_system", return_value=blade
    ) as login, patch(MOD + ".get_rest_api_version", return_value=api_version), patch(
        MOD + ".LooseVersion", side_effect=_version
    ), patch(
        MOD + ".get_error_message", side_effect=_message
    ), patch(
        MOD + ".context_not_in_fleet", side_effect=_not_in_fleet, create=True
    ), patch(
        MOD + ".Reference", side_effect=lambda **kwargs: kwargs
    ), patch(
        MOD + ".FileSystemExportPost", side_effect=lambda **kwargs: kwargs
    ), patch(
        MOD + ".FileSystemExport", side_effect=lambda **kwargs: kwargs
    ) as body:
        try:
            main()
        except SystemExit:
            pass
    return module, body, login


def _failed(module):
    """Return the failure message of a run that has to fail."""
    assert module.fail_json.called, "no failure, exit_json{0}".format(
        module.exit_json.call_args
    )
    module.exit_json.assert_not_called()
    return module.fail_json.call_args[1]["msg"]


def _changed(module):
    """Return the changed flag of a run that has to succeed."""
    assert not module.fail_json.called, module.fail_json.call_args
    module.exit_json.assert_called_once()
    return module.exit_json.call_args[1]["changed"]


def _writes(blade):
    """Names of the write calls a run made."""
    return [
        call[0]
        for call in blade.method_calls
        if call[0].split("_")[0] in ("post", "patch", "delete")
    ]


REALM = {"filesystem": "tenant1::fs1", "server": "tenant1::srv1"}


class TestFileSystemAndServerScope:
    """The file system and the server of an export are in one realm, or in none."""

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "task",
        [
            {"export_policy": "tenant1::nfs1"},
            {"rename": "exp2"},
        ],
    )
    def test_realm_file_system_on_default_server_fails(self, task, check_mode):
        """The default server is not in a realm: state=present is refused
        before the login, instead of a create the array refuses."""
        realm_export = _export(
            filesystem="tenant1::fs1", server="tenant1::srv1", policy="tenant1::nfs1"
        )
        blade = _blade([realm_export])
        module, body, login = _run(
            blade, check_mode=check_mode, filesystem="tenant1::fs1", **task
        )
        msg = _failed(module)
        assert "File system tenant1::fs1 is in realm tenant1" in msg
        assert "server _array_server is not in a realm" in msg
        assert "tenant1::<server>" in msg
        login.assert_not_called()
        assert blade.method_calls == []

    @pytest.mark.parametrize(
        "filesystem, server, said",
        [
            ("tenant1::fs1", "srv1", "server srv1 is not in a realm"),
            ("fs1", "tenant1::srv1", "File system fs1 is not in a realm"),
            ("tenant2::fs1", "tenant1::srv1", "File system tenant2::fs1 is in realm"),
        ],
    )
    def test_file_system_and_server_of_two_scopes_fail(self, filesystem, server, said):
        blade = _blade()
        module, body, login = _run(
            blade,
            check_mode=True,
            filesystem=filesystem,
            server=server,
            export_policy="nfs1",
        )
        msg = _failed(module)
        assert said in msg
        assert "must be in the same realm, or both outside of any realm" in msg
        # only the default server gets the advice about the default
        assert "default server" not in msg
        assert blade.method_calls == []

    def test_realm_spelled_in_another_case_is_the_same_realm(self):
        blade = _blade()
        module, body, login = _run(
            blade,
            filesystem="tenant1::fs1",
            server="TENANT1::srv1",
            export_policy="tenant1::nfs1",
        )
        assert _changed(module) is True
        assert _writes(blade) == ["post_file_system_exports"]

    @pytest.mark.parametrize("state", ["present"])
    @pytest.mark.parametrize("option", ["name", "rename"])
    def test_realm_qualified_export_name_fails(self, option, state):
        """The array refuses a colon in an export name; check mode said
        changed."""
        blade = _blade()
        task = dict(REALM, export_policy="tenant1::nfs1", state=state)
        task[option] = "tenant1::exp1"
        module, body, login = _run(blade, check_mode=True, **task)
        msg = _failed(module)
        assert "{0} tenant1::exp1 is not valid".format(option) in msg
        assert "never realm-qualified" in msg
        assert blade.method_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_realm_export_lifecycle_with_qualified_names(self, check_mode):
        """Create, rerun and delete of a realm export next to an array-level
        export of the same name: only the realm export is addressed."""
        twin = _export()
        blade = _blade([twin])
        task = dict(REALM, export_policy="tenant1::nfs1")
        module, body, login = _run(blade, check_mode=check_mode, **task)
        assert _changed(module) is True
        assert _writes(blade) == ([] if check_mode else ["post_file_system_exports"])
        if not check_mode:
            sent = blade.post_file_system_exports.call_args[1]
            assert sent["member_names"] == ["tenant1::fs1"]
            assert sent["policy_names"] == ["tenant1::nfs1"]
            assert sent["file_system_export"]["server"] == {"name": "tenant1::srv1"}

        realm_export = _export(
            filesystem="tenant1::fs1", server="tenant1::srv1", policy="tenant1::nfs1"
        )
        blade = _blade([twin, realm_export])
        module, body, login = _run(blade, check_mode=check_mode, **task)
        assert _changed(module) is False
        assert _writes(blade) == []

        module, body, login = _run(
            blade, check_mode=check_mode, state="absent", **REALM
        )
        assert _changed(module) is True
        if not check_mode:
            blade.delete_file_system_exports.assert_called_once_with(
                names=["tenant1::srv1::NFS::exp1"]
            )

    def test_array_level_export_is_handled_as_before(self):
        blade = _blade()
        module, body, login = _run(blade, export_policy="nfs1")
        assert _changed(module) is True
        sent = blade.post_file_system_exports.call_args[1]
        assert sent["member_names"] == ["fs1"]
        assert sent["policy_names"] == ["nfs1"]
        assert sent["file_system_export"] == {
            "export_name": "exp1",
            "server": {"name": "_array_server"},
        }

        blade = _blade([_export()])
        module, body, login = _run(blade, export_policy="nfs1")
        assert _changed(module) is False
        module, body, login = _run(blade, state="absent")
        assert _changed(module) is True
        blade.delete_file_system_exports.assert_called_once_with(
            names=["_array_server::NFS::exp1"]
        )


class TestNfsCreateNeedsPolicy:
    """An NFS export is created with an NFS export policy."""

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("scope", [{}, REALM])
    def test_nfs_create_without_policy_fails(self, scope, check_mode):
        """The SDK sent the policy name "None" ("Policy does not exist.")
        and check mode reported changed."""
        blade = _blade()
        module, body, login = _run(blade, check_mode=check_mode, **scope)
        msg = _failed(module)
        assert "export_policy is required to create NFS export exp1" in msg
        assert _writes(blade) == []

    def test_existing_nfs_export_needs_no_policy_in_the_task(self):
        blade = _blade([_export()])
        module, body, login = _run(blade)
        assert _changed(module) is False
        assert _writes(blade) == []

    def test_smb_create_defaults_to_the_built_in_policies(self):
        """The built-in policies serve every realm and are not looked up."""
        blade = _blade()
        module, body, login = _run(blade, type="SMB", **REALM)
        assert _changed(module) is True
        sent = blade.post_file_system_exports.call_args[1]
        assert sent["policy_names"] == ["_smb_client_allow_everyone"]
        assert sent["file_system_export"]["share_policy"] == {
            "name": "_smb_share_allow_everyone"
        }
        blade.get_smb_client_policies.assert_not_called()
        blade.get_smb_share_policies.assert_not_called()


class TestPolicyIsLookedUp:
    """A policy that does not exist fails the task before a change is reported."""

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_create_with_the_bare_name_of_a_realm_policy_fails(self, check_mode):
        blade = _blade()
        blade.get_nfs_export_policies.side_effect = _by_name(
            [_named("tenant1::nfs3")], "NFS export policy does not exist."
        )
        module, body, login = _run(
            blade, check_mode=check_mode, export_policy="nfs3", **REALM
        )
        msg = _failed(module)
        assert msg.startswith("NFS export policy nfs3 does not exist.")
        assert "a policy of that realm is named tenant1::nfs3" in msg
        assert _writes(blade) == []

    def test_create_with_a_missing_policy_at_array_level_has_no_realm_advice(self):
        blade = _blade()
        module, body, login = _run(blade, check_mode=True, export_policy="nfs9")
        assert _failed(module) == "NFS export policy nfs9 does not exist."

    @pytest.mark.parametrize(
        "task, said",
        [
            ({"client_policy": "client9"}, "SMB client policy client9 does not exist."),
            ({"share_policy": "share9"}, "SMB share policy share9 does not exist."),
        ],
    )
    def test_smb_create_with_a_missing_policy_fails(self, task, said):
        blade = _blade()
        module, body, login = _run(blade, check_mode=True, type="SMB", **task)
        assert _failed(module) == said

    def test_policy_read_refused_is_reported_with_the_array_message(self):
        blade = _blade()
        blade.get_nfs_export_policies.side_effect = None
        blade.get_nfs_export_policies.return_value = _error(
            "Operation not permitted.", 403
        )
        module, body, login = _run(blade, check_mode=True, export_policy="nfs1")
        assert _failed(module) == (
            "Failed to read NFS export policy nfs1. Error: Operation not permitted."
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_nfs_policy_change_to_a_missing_policy_fails(self, check_mode):
        """Check mode reported changed; the array answers a real run with
        "Policy does not exist."."""
        blade = _blade(
            [
                _export(
                    filesystem="tenant1::fs1",
                    server="tenant1::srv1",
                    policy="tenant1::nfs1",
                )
            ]
        )
        module, body, login = _run(
            blade, check_mode=check_mode, export_policy="nfs3", **REALM
        )
        msg = _failed(module)
        assert msg.startswith("NFS export policy nfs3 does not exist.")
        assert "tenant1::nfs3" in msg
        assert _writes(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_nfs_policy_change_to_an_existing_policy(self, check_mode):
        blade = _blade(
            [
                _export(
                    filesystem="tenant1::fs1",
                    server="tenant1::srv1",
                    policy="tenant1::nfs1",
                )
            ]
        )
        module, body, login = _run(
            blade, check_mode=check_mode, export_policy="tenant1::nfs2", **REALM
        )
        assert _changed(module) is True
        blade.get_nfs_export_policies.assert_called_once_with(names=["tenant1::nfs2"])
        if check_mode:
            assert _writes(blade) == []
        else:
            body.assert_called_with(policy={"name": "tenant1::nfs2"})
            blade.patch_file_system_exports.assert_called_once_with(
                names=["tenant1::srv1::NFS::exp1"],
                file_system_export={"policy": {"name": "tenant1::nfs2"}},
            )

    def test_policy_named_in_another_case_is_not_a_change(self):
        """The array matches names without regard to case."""
        blade = _blade(
            [
                _export(
                    filesystem="tenant1::fs1",
                    server="tenant1::srv1",
                    policy="tenant1::nfs1",
                )
            ]
        )
        module, body, login = _run(blade, export_policy="Tenant1::NFS1", **REALM)
        assert _changed(module) is False
        assert _writes(blade) == []
        blade.get_nfs_export_policies.assert_not_called()

        smb = _export(
            protocol="SMB",
            policy="_smb_client_allow_everyone",
            share_policy="_smb_share_allow_everyone",
        )
        blade = _blade([smb])
        module, body, login = _run(
            blade,
            type="SMB",
            client_policy="_SMB_client_allow_everyone",
            share_policy="_SMB_share_allow_everyone",
        )
        assert _changed(module) is False
        assert _writes(blade) == []

    @pytest.mark.parametrize(
        "task, said",
        [
            ({"client_policy": "client1"}, "SMB client policy client1 does not exist."),
            ({"share_policy": "share9"}, "SMB share policy share9 does not exist."),
        ],
    )
    def test_smb_policy_change_to_a_missing_policy_fails(self, task, said):
        smb = _export(
            filesystem="tenant1::fs1",
            server="tenant1::srv1",
            protocol="SMB",
            policy="_smb_client_allow_everyone",
            share_policy="_smb_share_allow_everyone",
        )
        blade = _blade([smb])
        module, body, login = _run(
            blade, check_mode=True, type="SMB", **dict(REALM, **task)
        )
        msg = _failed(module)
        assert msg.startswith(said)
        assert "tenant1::" + said.split()[3] in msg

    def test_smb_policy_change_to_existing_policies(self):
        smb = _export(
            filesystem="tenant1::fs1",
            server="tenant1::srv1",
            protocol="SMB",
            policy="_smb_client_allow_everyone",
            share_policy="_smb_share_allow_everyone",
        )
        blade = _blade([smb])
        task = dict(
            REALM,
            type="SMB",
            client_policy="tenant1::client1",
            share_policy="tenant1::share1",
        )
        module, body, login = _run(blade, check_mode=True, **task)
        assert _changed(module) is True
        assert _writes(blade) == []
        module, body, login = _run(blade, **task)
        assert _changed(module) is True
        blade.patch_file_system_exports.assert_called_once_with(
            names=["tenant1::srv1::SMB::exp1"],
            file_system_export={
                "share_policy": {"name": "tenant1::share1"},
                "policy": {"name": "tenant1::client1"},
            },
        )


class TestArrayRefusalOfAPolicy:
    """The array decides which existing policy may serve an export; its
    refusal is completed with the form of the names that it accepts."""

    def test_update_refused_for_a_realm_export(self):
        blade = _blade(
            [
                _export(
                    filesystem="tenant1::fs1",
                    server="tenant1::srv1",
                    policy="tenant1::nfs1",
                )
            ]
        )
        blade.patch_file_system_exports.return_value = _error(SAME_REALM)
        module, body, login = _run(blade, export_policy="nfs1", **REALM)
        assert _failed(module) == (
            "Failed to update export tenant1::srv1::NFS::exp1. Error: "
            + SAME_REALM
            + ". "
            "The export is in realm tenant1: use a policy of that realm, named "
            "tenant1::<policy>."
        )

    def test_smb_update_refused_names_the_built_in_policies_too(self):
        smb = _export(
            filesystem="tenant1::fs1",
            server="tenant1::srv1",
            protocol="SMB",
            policy="_smb_client_allow_everyone",
            share_policy="_smb_share_allow_everyone",
        )
        blade = _blade([smb])
        blade.patch_file_system_exports.return_value = _error(SAME_REALM)
        module, body, login = _run(blade, type="SMB", share_policy="share1", **REALM)
        assert _failed(module).endswith(
            "use a policy of that realm, named tenant1::<policy>, or a built-in policy."
        )

    def test_create_refused_for_an_array_level_export(self):
        """A policy named with a realm never reaches the array for such an
        export; should the array refuse another one, the advice fits."""
        blade = _blade()
        blade.post_file_system_exports.return_value = _error(SAME_REALM)
        module, body, login = _run(blade, export_policy="nfs1")
        assert _failed(module) == (
            "Failed to create export exp1 for fs1. Error: " + SAME_REALM + ". "
            "The export is not in a realm: use a policy that is not in a realm either."
        )

    def test_any_other_refusal_is_relayed_as_it_is(self):
        blade = _blade()
        blade.post_file_system_exports.return_value = _error("Export name is in use.")
        module, body, login = _run(blade, export_policy="nfs1")
        assert _failed(module) == (
            "Failed to create export exp1 for fs1. Error: Export name is in use."
        )


class TestReadsAreChecked:
    """A read that fails is reported; only "does not exist" means absent."""

    @pytest.mark.parametrize("fs_missing", ["File system does not exist.", None])
    def test_create_for_a_missing_file_system_fails_in_check_mode(self, fs_missing):
        """A missing name is an error for one administrator and an empty
        list for a realm-scoped one; check mode reported changed for both."""
        blade = _blade(fs_missing=fs_missing)
        module, body, login = _run(
            blade, check_mode=True, filesystem="fs9", export_policy="nfs1"
        )
        assert _failed(module) == "File system fs9 does not exist."

    def test_file_system_read_refused_is_reported(self):
        blade = _blade(fs_missing="Operation not permitted.")
        module, body, login = _run(
            blade, check_mode=True, filesystem="fs9", export_policy="nfs1"
        )
        assert _failed(module) == (
            "Failed to read file system fs9. Error: Operation not permitted."
        )

    @pytest.mark.parametrize("state", ["present", "absent"])
    def test_export_read_failure_is_not_an_absent_export(self, state):
        """A failed lookup led to a create attempt, or to an unchanged
        state=absent while the export may exist."""
        blade = _blade([_export()])
        blade.get_file_system_exports.side_effect = None
        blade.get_file_system_exports.return_value = _error("Syntax error in query.")
        module, body, login = _run(blade, state=state, export_policy="nfs1")
        assert _failed(module) == (
            "Failed to read export exp1 of file system fs1. Error: "
            "Syntax error in query."
        )
        assert _writes(blade) == []

    def test_export_lookup_goes_by_the_items_returned(self):
        """An answer can count items it does not return."""
        blade = _blade()
        res = _response()
        res.total_item_count = 1
        blade.get_file_system_exports.side_effect = None
        blade.get_file_system_exports.return_value = res
        module, body, login = _run(blade, state="absent")
        assert _changed(module) is False

    @pytest.mark.parametrize("server_missing", SERVER_MISSING)
    def test_missing_server_keeps_its_message(self, server_missing):
        blade = _blade(server_missing=server_missing)
        module, body, login = _run(blade, server="srv9", export_policy="nfs1")
        assert _failed(module) == "Server srv9 does not exist."
        assert _writes(blade) == []

    @pytest.mark.parametrize("server_missing", SERVER_MISSING)
    @pytest.mark.parametrize("task", [{"export_policy": "tenant1::nfs1"}])
    def test_missing_server_of_a_realm_keeps_its_message(self, task, server_missing):
        """A name in the realm form is answered as any other name is."""
        blade = _blade(server_missing=server_missing)
        module, body, login = _run(
            blade,
            check_mode=True,
            filesystem="tenant1::fs1",
            server="tenant1::srv9",
            **task
        )
        assert _failed(module) == "Server tenant1::srv9 does not exist."
        blade.get_file_system_exports.assert_not_called()
        assert _writes(blade) == []

    def test_server_read_refused_is_reported(self):
        """Any failed read used to be reported as a server that does not exist."""
        blade = _blade()
        blade.get_servers.side_effect = None
        blade.get_servers.return_value = _error("Internal error.", 500)
        module, body, login = _run(blade, export_policy="nfs1")
        assert _failed(module) == (
            "Failed to read server _array_server. Error: Internal error."
        )


class TestServerAnsweredWithAnEmptyList:
    """Purity//FB 4.5.17 answers a server it does not find with an empty list.

    The read succeeds and names no server. It was taken for a server that
    exists, so check mode reported a create that the real run cannot make.
    state=absent does not ask for the server.
    """

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "task",
        [
            {"export_policy": "nfs1"},
            {"type": "SMB"},
            {"rename": "exp2"},
        ],
    )
    def test_server_that_is_not_in_the_answer_is_missing(self, task, check_mode):
        blade = _blade(server_missing=None)
        module, body, login = _run(blade, check_mode=check_mode, server="srv9", **task)
        assert _failed(module) == "Server srv9 does not exist."
        blade.get_servers.assert_called_once_with(names=["srv9"])
        blade.get_file_system_exports.assert_not_called()
        assert _writes(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_the_answer_is_read_not_only_its_status(self, check_mode):
        """The client hands the items over as an iterator, not as a list."""
        blade = _blade()
        res = _response()
        res.items = iter([])
        blade.get_servers.side_effect = None
        blade.get_servers.return_value = res
        module, body, login = _run(
            blade, check_mode=check_mode, server="srv9", export_policy="nfs1"
        )
        assert _failed(module) == "Server srv9 does not exist."
        assert _writes(blade) == []

    @pytest.mark.parametrize("server_missing", SERVER_MISSING)
    @pytest.mark.parametrize("server", ["_array_server", "srv1", "SRV1"])
    def test_server_that_exists_is_found_as_before(self, server, server_missing):
        """Both versions answer a server that exists with that server."""
        blade = _blade(server_missing=server_missing)
        module, body, login = _run(
            blade, check_mode=True, server=server, export_policy="nfs1"
        )
        assert _changed(module) is True
        assert _writes(blade) == []

    @pytest.mark.parametrize("server_missing", SERVER_MISSING)
    @pytest.mark.parametrize("server", ["tenant1::srv1", "TENANT1::SRV1"])
    def test_server_of_a_realm_that_exists_is_found_as_before(
        self, server, server_missing
    ):
        blade = _blade(server_missing=server_missing)
        module, body, login = _run(
            blade,
            check_mode=True,
            filesystem="tenant1::fs1",
            server=server,
            export_policy="tenant1::nfs1",
        )
        assert _changed(module) is True
        assert _writes(blade) == []

    def test_server_handed_over_as_an_iterator_is_found(self):
        blade = _blade()
        res = _response()
        res.items = iter([_named("srv1")])
        blade.get_servers.side_effect = None
        blade.get_servers.return_value = res
        module, body, login = _run(blade, server="srv1", export_policy="nfs1")
        assert _changed(module) is True
        assert _writes(blade) == ["post_file_system_exports"]

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_export_on_a_server_that_exists_is_removed_as_before(self, check_mode):
        blade = _blade([_export(server="srv1")], server_missing=None)
        module, body, login = _run(
            blade, check_mode=check_mode, server="srv1", state="absent"
        )
        assert _changed(module) is True
        assert _writes(blade) == ([] if check_mode else ["delete_file_system_exports"])


class TestFleetContext:
    """The lookups made before a change is reported follow the fleet context."""

    def test_lookups_before_a_create_carry_the_context(self):
        blade = _blade()
        module, body, login = _run(
            blade, check_mode=True, export_policy="nfs1", context="array2"
        )
        assert _changed(module) is True
        blade.get_file_systems.assert_any_call(names=["fs1"], context_names=["array2"])
        blade.get_nfs_export_policies.assert_called_once_with(
            names=["nfs1"], context_names=["array2"]
        )
        assert _writes(blade) == []

    def test_policy_lookup_before_an_update_carries_the_context(self):
        smb = _export(
            protocol="SMB",
            policy="_smb_client_allow_everyone",
            share_policy="_smb_share_allow_everyone",
        )
        blade = _blade([smb])
        module, body, login = _run(
            blade, check_mode=True, type="SMB", share_policy="share1", context="array2"
        )
        assert _changed(module) is True
        blade.get_smb_share_policies.assert_called_once_with(
            names=["share1"], context_names=["array2"]
        )
        blade.get_smb_client_policies.assert_not_called()
        assert _writes(blade) == []

    def test_missing_policy_in_a_context_fails(self):
        blade = _blade()
        module, body, login = _run(
            blade, check_mode=True, export_policy="nfs9", context="array2"
        )
        assert _failed(module) == "NFS export policy nfs9 does not exist."


class TestNamesAddressOneObject:
    """The file system, the server and each policy of an export are one
    object each, and an empty name addresses nothing."""

    @pytest.mark.parametrize("state", ["present"])
    @pytest.mark.parametrize(
        "task, said",
        [
            ({"filesystem": "fs1,fs1"}, "filesystem fs1,fs1 is not valid"),
            (
                {"server": "srv1,_array_server"},
                "server srv1,_array_server is not valid",
            ),
        ],
    )
    def test_a_list_of_names_fails(self, task, said, state):
        """The array reads a comma as the separator of a list. Where every
        name of the list exists the lookups passed, so check mode reported
        a create for a name that is not one object."""
        blade = _blade()
        params = dict({"export_policy": "nfs1", "state": state}, **task)
        module, body, login = _run(blade, check_mode=True, **params)
        msg = _failed(module)
        assert said in msg
        assert "a comma separates the names of a list" in msg
        assert "an export has one" in msg
        login.assert_not_called()
        assert blade.method_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "task, said",
        [
            ({"export_policy": "nfs1,nfs2"}, "export_policy nfs1,nfs2 is not valid"),
            (
                {"type": "SMB", "client_policy": "tenant1::client1,tenant1::client1"},
                "client_policy tenant1::client1,tenant1::client1 is not valid",
            ),
            (
                {"type": "SMB", "share_policy": "share1,_smb_share_allow_everyone"},
                "share_policy share1,_smb_share_allow_everyone is not valid",
            ),
        ],
    )
    def test_a_list_of_policies_fails(self, task, said, check_mode):
        blade = _blade()
        module, body, login = _run(blade, check_mode=check_mode, **task)
        msg = _failed(module)
        assert said in msg
        assert "a comma separates the names of a list" in msg
        assert "an export has one" in msg
        login.assert_not_called()
        assert blade.method_calls == []

    @pytest.mark.parametrize("state", ["present"])
    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "task, said",
        [
            (
                {"filesystem": "fs*"},
                "filesystem fs* is not valid: an asterisk makes the name a "
                "pattern that several names can match, and an export has one "
                "file system.",
            ),
            (
                dict(REALM, filesystem="tenant1::*"),
                "filesystem tenant1::* is not valid: an asterisk makes the name "
                "a pattern that several names can match, and an export has one "
                "file system.",
            ),
            (
                {"server": "srv*"},
                "server srv* is not valid: an asterisk makes the name a pattern "
                "that several names can match, and an export has one server.",
            ),
        ],
    )
    def test_a_pattern_as_file_system_or_server_fails(
        self, task, said, check_mode, state
    ):
        """The array reads an asterisk as a pattern: the lookup of the file
        system passed for any name that fits it, check mode reported a
        create, and the export of another file system was changed or
        removed."""
        blade = _blade([_export(), _export(export_name="exp1", server="srv1")])
        params = dict({"export_policy": "nfs2", "state": state}, **task)
        module, body, login = _run(blade, check_mode=check_mode, **params)
        assert _failed(module) == said
        login.assert_not_called()
        assert blade.method_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "task, said",
        [
            (
                {"export_policy": "nfs*"},
                "export_policy nfs* is not valid: an asterisk makes the name a "
                "pattern that several names can match, and an export has one "
                "NFS export policy.",
            ),
            (
                {"type": "SMB", "client_policy": "_smb*"},
                "client_policy _smb* is not valid: an asterisk makes the name a "
                "pattern that several names can match, and an export has one "
                "SMB client policy.",
            ),
            (
                {"type": "SMB", "share_policy": "*"},
                "share_policy * is not valid: an asterisk makes the name a "
                "pattern that several names can match, and an export has one "
                "SMB share policy.",
            ),
        ],
    )
    def test_a_pattern_as_policy_fails(self, task, said, check_mode):
        """The lookup of the policy passed for any name that fits the
        pattern, so check mode reported a create."""
        blade = _blade()
        module, body, login = _run(blade, check_mode=check_mode, **task)
        assert _failed(module) == said
        login.assert_not_called()
        assert blade.method_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "task, existing",
        [
            ({"export_policy": "nfs1,nfs2"}, _export()),
            ({"export_policy": "nfs*"}, _export()),
            (
                {"type": "SMB", "client_policy": "*", "share_policy": "a,b"},
                _export(
                    protocol="SMB",
                    policy="_smb_client_allow_everyone",
                    share_policy="_smb_share_allow_everyone",
                ),
            ),
        ],
    )
    def test_absent_does_not_judge_the_policy_names(self, task, existing, check_mode):
        """state=absent does not use the policies of the task."""
        blade = _blade([existing])
        module, body, login = _run(blade, check_mode=check_mode, state="absent", **task)
        assert _changed(module) is True
        if check_mode:
            assert _writes(blade) == []
        else:
            blade.delete_file_system_exports.assert_called_once_with(
                names=[existing.name]
            )

    def test_a_policy_of_the_other_protocol_is_not_judged(self):
        """An NFS task does not use share_policy, as before."""
        blade = _blade([_export()])
        module, body, login = _run(blade, export_policy="nfs1", share_policy="a,b")
        assert _changed(module) is False
        assert _writes(blade) == []

    @pytest.mark.parametrize("state", ["present"])
    @pytest.mark.parametrize("option", ["name", "filesystem", "server"])
    @pytest.mark.parametrize("value", ["", "  "])
    def test_an_empty_name_fails(self, option, value, state):
        """An empty export name was reported as a create in check mode, and
        an empty file system or server as a failed read without a name."""
        blade = _blade()
        task = {"export_policy": "nfs1", "state": state, option: value}
        module, body, login = _run(blade, check_mode=True, **task)
        assert _failed(module) == "{0} cannot be empty.".format(option)
        login.assert_not_called()
        assert blade.method_calls == []


REALM_SMB = dict(REALM, type="SMB")
NOT_IN_A_REALM = (
    " The export is not in a realm: use a policy that is not in a realm either."
)
IN_TENANT1 = (
    " The export is in realm tenant1: use a policy of that realm, named "
    "tenant1::<policy>"
)


class TestPolicyOfAnotherRealm:
    """A policy named with a realm serves only the exports of that realm."""

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "task, said",
        [
            (
                {"export_policy": "tenant1::nfs1"},
                "export_policy tenant1::nfs1 is a policy of realm tenant1."
                + NOT_IN_A_REALM,
            ),
            (
                dict(REALM, export_policy="tenant2::nfs1"),
                "export_policy tenant2::nfs1 is a policy of realm tenant2."
                + IN_TENANT1
                + ".",
            ),
            (
                {"type": "SMB", "client_policy": "tenant1::client1"},
                "client_policy tenant1::client1 is a policy of realm tenant1."
                + NOT_IN_A_REALM,
            ),
            (
                {"type": "SMB", "share_policy": "tenant1::share1"},
                "share_policy tenant1::share1 is a policy of realm tenant1."
                + NOT_IN_A_REALM,
            ),
            (
                dict(REALM_SMB, client_policy="tenant2::client1"),
                "client_policy tenant2::client1 is a policy of realm tenant2."
                + IN_TENANT1
                + ", or a built-in policy.",
            ),
            (
                dict(
                    REALM_SMB,
                    client_policy="tenant1::client1",
                    share_policy="tenant2::share1",
                ),
                "share_policy tenant2::share1 is a policy of realm tenant2."
                + IN_TENANT1
                + ", or a built-in policy.",
            ),
        ],
    )
    def test_policy_of_another_realm_fails(self, task, said, check_mode):
        """Check mode reported a create that the array refuses, and for a
        realm that the caller cannot see the policy was reported missing."""
        blade = _blade()
        module, body, login = _run(blade, check_mode=check_mode, **task)
        assert _failed(module) == said
        login.assert_not_called()
        assert blade.method_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "task, existing",
        [
            ({"export_policy": "tenant1::nfs1"}, _export()),
            (
                dict(REALM, export_policy="tenant2::nfs1"),
                _export(
                    filesystem="tenant1::fs1",
                    server="tenant1::srv1",
                    policy="tenant1::nfs1",
                ),
            ),
            (
                {"type": "SMB", "share_policy": "tenant1::share1"},
                _export(
                    protocol="SMB",
                    policy="_smb_client_allow_everyone",
                    share_policy="_smb_share_allow_everyone",
                ),
            ),
        ],
    )
    def test_absent_does_not_judge_the_policy(self, task, existing, check_mode):
        """state=absent does not use the policies of the task: a policy it
        still carries does not stop the removal of the export."""
        blade = _blade([existing])
        module, body, login = _run(blade, check_mode=check_mode, state="absent", **task)
        assert _changed(module) is True
        if check_mode:
            assert _writes(blade) == []
        else:
            blade.delete_file_system_exports.assert_called_once_with(
                names=[existing.name]
            )
        blade.get_nfs_export_policies.assert_not_called()
        blade.get_smb_share_policies.assert_not_called()

    def test_absent_of_a_missing_export_does_not_judge_the_policy(self):
        blade = _blade()
        module, body, login = _run(blade, state="absent", export_policy="tenant1::nfs1")
        assert _changed(module) is False
        assert _writes(blade) == []

    @pytest.mark.parametrize("policy", [" tenant1::nfs1", "tenant1::nfs1 "])
    def test_blanks_around_the_name_of_a_policy_of_the_realm(self, policy):
        """The array ignores blanks around a name, so the realm is the same."""
        blade = _blade()
        module, body, login = _run(blade, export_policy=policy, **REALM)
        assert _changed(module) is True
        sent = blade.post_file_system_exports.call_args[1]
        assert sent["policy_names"] == [policy]

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_policy_change_to_another_realm_fails(self, check_mode):
        """Check mode reported a policy change that the array refuses."""
        blade = _blade([_export()])
        module, body, login = _run(
            blade, check_mode=check_mode, export_policy="tenant1::nfs2"
        )
        assert _failed(module) == (
            "export_policy tenant1::nfs2 is a policy of realm tenant1." + NOT_IN_A_REALM
        )
        login.assert_not_called()
        assert blade.method_calls == []

    def test_realm_of_the_policy_in_another_case_is_the_same_realm(self):
        blade = _blade()
        module, body, login = _run(blade, export_policy="TENANT1::nfs1", **REALM)
        assert _changed(module) is True
        sent = blade.post_file_system_exports.call_args[1]
        assert sent["policy_names"] == ["TENANT1::nfs1"]

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_policy_without_a_realm_is_left_to_the_array(self, check_mode):
        """A name without a realm may be a built-in policy, which serves
        every realm, so the array decides."""
        blade = _blade()
        task = dict(REALM, export_policy="nfs1")
        module, body, login = _run(blade, check_mode=check_mode, **task)
        assert _changed(module) is True
        assert _writes(blade) == ([] if check_mode else ["post_file_system_exports"])

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_built_in_policies_named_for_a_realm_export(self, check_mode):
        blade = _blade()
        task = dict(
            REALM_SMB,
            client_policy="_smb_client_allow_everyone",
            share_policy="_smb_share_allow_everyone",
        )
        module, body, login = _run(blade, check_mode=check_mode, **task)
        assert _changed(module) is True
        if not check_mode:
            sent = blade.post_file_system_exports.call_args[1]
            assert sent["member_names"] == ["tenant1::fs1"]
            assert sent["policy_names"] == ["_smb_client_allow_everyone"]
            assert sent["file_system_export"]["share_policy"] == {
                "name": "_smb_share_allow_everyone"
            }

    @pytest.mark.parametrize(
        "task",
        [
            {"export_policy": "nfs1", "share_policy": "tenant1::share1"},
            {"export_policy": "nfs1", "client_policy": "tenant1::client1"},
            {"type": "SMB", "export_policy": "tenant1::nfs1"},
        ],
    )
    def test_a_policy_of_the_other_protocol_is_not_judged(self, task):
        """A task does not use the policy options of the other protocol."""
        blade = _blade()
        module, body, login = _run(blade, **task)
        assert _changed(module) is True
        assert _writes(blade) == ["post_file_system_exports"]

    def test_a_name_with_an_empty_realm_is_left_to_the_array(self):
        blade = _blade()
        module, body, login = _run(
            blade, check_mode=True, export_policy="::nfs1", **REALM
        )
        assert _failed(module).startswith("NFS export policy ::nfs1 does not exist.")

    def test_file_system_and_server_scope_is_judged_first(self):
        blade = _blade()
        module, body, login = _run(
            blade,
            check_mode=True,
            filesystem="tenant1::fs1",
            export_policy="tenant2::nfs1",
        )
        assert "server _array_server is not in a realm" in _failed(module)


NO_EXPORT = (
    "Cannot rename export exp1 to exp2: file system {0} has no {1} export "
    "exp1 on server {2}."
)


class TestRenameOfAMissingExport:
    """A rename whose export does not exist is settled by the new name: an
    export that has it was renamed by an earlier run, anything else fails."""

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "task, said",
        [
            ({}, NO_EXPORT.format("fs1", "NFS", "_array_server")),
            (REALM, NO_EXPORT.format("tenant1::fs1", "NFS", "tenant1::srv1")),
            ({"type": "SMB"}, NO_EXPORT.format("fs1", "SMB", "_array_server")),
            (
                {"export_policy": "nfs1"},
                NO_EXPORT.format("fs1", "NFS", "_array_server"),
            ),
        ],
    )
    def test_neither_export_exists_fails(self, task, said, check_mode):
        """The task reported ok with nothing renamed."""
        blade = _blade()
        module, body, login = _run(blade, check_mode=check_mode, rename="exp2", **task)
        assert _failed(module) == said
        assert _writes(blade) == []

    @pytest.mark.parametrize(
        "other",
        [
            {"filesystem": "tenant1::fs1", "server": "tenant1::srv1"},
            {"server": "srv1"},
            {
                "protocol": "SMB",
                "policy": "_smb_client_allow_everyone",
                "share_policy": "_smb_share_allow_everyone",
            },
        ],
    )
    def test_new_name_on_another_export_is_not_the_renamed_one(self, other):
        """Only the export of this file system, server and protocol counts."""
        blade = _blade([_export(export_name="exp2", **other)])
        module, body, login = _run(blade, check_mode=True, rename="exp2")
        assert _failed(module) == NO_EXPORT.format("fs1", "NFS", "_array_server")
        assert _writes(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_export_that_a_pattern_matches_is_not_the_renamed_one(self, check_mode):
        """The array reads * in a filter as a pattern, so it returns an
        export that has another name."""
        blade = _blade([_export(export_name="exp2")])
        module, body, login = _run(blade, check_mode=check_mode, rename="exp*")
        assert _failed(module) == (
            "Cannot rename export exp1 to exp*: file system fs1 has no NFS "
            "export exp1 on server _array_server."
        )
        assert blade.get_file_system_exports.call_count == 2
        assert _writes(blade) == []

    def test_new_name_in_another_case_is_the_renamed_export(self):
        """The array matches names without regard to case."""
        blade = _blade(
            [
                _export(
                    export_name="EXP2",
                    filesystem="Tenant1::fs1",
                    server="Tenant1::srv1",
                    policy="tenant1::nfs1",
                )
            ]
        )
        module, body, login = _run(blade, rename="exp2", **REALM)
        assert _changed(module) is False
        assert _writes(blade) == []

    def test_same_name_as_rename_for_a_missing_export_fails(self):
        blade = _blade()
        module, body, login = _run(blade, rename="exp1", export_policy="nfs1")
        assert _failed(module) == (
            "Cannot rename export exp1 to exp1: file system fs1 has no NFS "
            "export exp1 on server _array_server."
        )
        assert _writes(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "task, renamed",
        [
            ({}, _export(export_name="exp2")),
            (
                REALM,
                _export(
                    export_name="exp2",
                    filesystem="tenant1::fs1",
                    server="tenant1::srv1",
                    policy="tenant1::nfs1",
                ),
            ),
        ],
    )
    def test_export_that_has_the_new_name_is_unchanged(self, task, renamed, check_mode):
        """The second run of a rename, next to a namesake in the other scope."""
        namesake = _export(
            export_name="exp2", filesystem="tenant2::fs1", server="tenant2::srv1"
        )
        blade = _blade([namesake, renamed])
        module, body, login = _run(blade, check_mode=check_mode, rename="exp2", **task)
        assert _changed(module) is False
        assert _writes(blade) == []

    def test_nothing_else_is_applied_to_an_export_renamed_before(self):
        blade = _blade([_export(export_name="exp2")])
        module, body, login = _run(blade, rename="exp2", export_policy="nfs2")
        assert _changed(module) is False
        assert _writes(blade) == []
        blade.get_nfs_export_policies.assert_not_called()

    def test_failed_read_of_the_new_name_is_reported(self):
        blade = _blade()
        blade.get_file_system_exports.side_effect = [
            _response(),
            _error("Internal error.", 500),
        ]
        module, body, login = _run(blade, rename="exp2")
        assert _failed(module) == (
            "Failed to read export exp2 of file system fs1. Error: Internal error."
        )

    def test_lookup_of_the_new_name_carries_the_context(self):
        blade = _blade([_export(export_name="exp2")])
        module, body, login = _run(blade, rename="exp2", context="array2")
        assert _changed(module) is False
        calls = blade.get_file_system_exports.call_args_list
        assert len(calls) == 2
        assert "export_name='exp2'" in calls[1][1]["filter"]
        assert calls[1][1]["context_names"] == ["array2"]

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_existing_export_is_renamed_as_before(self, check_mode):
        blade = _blade([_export()])
        module, body, login = _run(blade, check_mode=check_mode, rename="exp2")
        assert _changed(module) is True
        # the export of the task, then the exports that have the new name
        assert blade.get_file_system_exports.call_count == 2
        if check_mode:
            assert _writes(blade) == []
        else:
            blade.patch_file_system_exports.assert_called_once_with(
                names=["_array_server::NFS::exp1"],
                file_system_export={"export_name": "exp2"},
            )

    def test_absent_with_rename_for_a_missing_export_is_unchanged(self):
        """rename is not used by state=absent, as before."""
        blade = _blade()
        module, body, login = _run(blade, state="absent", rename="exp2")
        assert _changed(module) is False
        assert blade.get_file_system_exports.call_count == 1


class TestOnlyTheExportOfTheTask:
    """The filter of the export lookup reads an asterisk as a pattern, and a
    quote in a name ends its quoted text, so the answer can hold another
    export. Only the export the task names is changed or removed."""

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["exp*", "*"])
    def test_absent_with_a_pattern_as_name_removes_nothing(self, name, check_mode):
        """The export that fits the pattern was removed."""
        blade = _blade([_export()])
        module, body, login = _run(
            blade, check_mode=check_mode, state="absent", name=name
        )
        assert _changed(module) is False
        assert _writes(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_a_pattern_as_name_does_not_change_another_export(self, check_mode):
        """The export that fits the pattern got the policy of the task. The
        name of the task is the name of a second export of the protocol."""
        blade = _blade([_export()])
        module, body, login = _run(
            blade, check_mode=check_mode, name="exp*", export_policy="nfs2"
        )
        assert "already has NFS export exp1 on server _array_server" in _failed(module)
        assert _writes(blade) == []

    def test_a_new_export_with_a_pattern_as_name_is_left_to_the_array(self):
        """What an export name may hold is the rule of the array."""
        blade = _blade([_export(filesystem="tenant1::fs1", server="tenant1::srv1")])
        module, body, login = _run(blade, name="exp*", export_policy="nfs2")
        assert _changed(module) is True
        assert _writes(blade) == ["post_file_system_exports"]
        sent = blade.post_file_system_exports.call_args[1]
        assert sent["file_system_export"]["export_name"] == "exp*"

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_a_pattern_as_name_does_not_rename_another_export(self, check_mode):
        """The export that fits the pattern was renamed."""
        blade = _blade([_export()])
        module, body, login = _run(
            blade, check_mode=check_mode, name="exp*", rename="exp2"
        )
        assert _failed(module) == (
            "Cannot rename export exp* to exp2: file system fs1 has no NFS "
            "export exp* on server _array_server."
        )
        assert _writes(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_a_quote_in_the_name_does_not_reach_another_export(self, check_mode):
        """A quote ends the quoted text of the filter, and the array answers
        with the export that the rest of the name selects."""
        blade = _blade()
        blade.get_file_system_exports.side_effect = None
        blade.get_file_system_exports.return_value = _response([_export()])
        module, body, login = _run(
            blade,
            check_mode=check_mode,
            state="absent",
            name="none' or export_name='exp1",
        )
        assert _changed(module) is False
        assert _writes(blade) == []

    def test_the_export_of_the_task_is_picked_from_the_answer(self):
        """Names are matched without regard to case, as the array does."""
        blade = _blade()
        mine = _export(export_name="EXP1", filesystem="FS1")
        blade.get_file_system_exports.side_effect = None
        blade.get_file_system_exports.return_value = _response(
            [_export(filesystem="tenant1::fs1"), _export(server="srv1"), mine]
        )
        module, body, login = _run(blade, state="absent")
        assert _changed(module) is True
        blade.delete_file_system_exports.assert_called_once_with(names=[mine.name])


SMB = {
    "protocol": "SMB",
    "policy": "_smb_client_allow_everyone",
    "share_policy": "_smb_share_allow_everyone",
}
IN_REALM = {
    "filesystem": "tenant1::fs1",
    "server": "tenant1::srv1",
    "policy": "tenant1::nfs1",
}
ONE_EXPORT = (
    "Cannot create {0} export exp2: file system {1} already has {0} export "
    "{2} on server {3}, and a file system has one export of a protocol on a "
    "server. To change the name of that export, give it as name and the new "
    "name as rename."
)


class TestOneExportOfAProtocolOnAServer:
    """A file system has one export of a protocol on a server: a second one
    is refused before a change is reported."""

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "existing, task, said",
        [
            (
                _export(),
                {"export_policy": "nfs1"},
                ONE_EXPORT.format("NFS", "fs1", "exp1", "_array_server"),
            ),
            (
                _export(export_name="fs1", policy=None),
                {"export_policy": "nfs1"},
                ONE_EXPORT.format("NFS", "fs1", "fs1", "_array_server"),
            ),
            (
                _export(**SMB),
                {"type": "SMB"},
                ONE_EXPORT.format("SMB", "fs1", "exp1", "_array_server"),
            ),
            (
                _export(server="srv1"),
                {"server": "srv1", "export_policy": "nfs1"},
                ONE_EXPORT.format("NFS", "fs1", "exp1", "srv1"),
            ),
            (
                _export(**IN_REALM),
                dict(REALM, export_policy="tenant1::nfs1"),
                ONE_EXPORT.format("NFS", "tenant1::fs1", "exp1", "tenant1::srv1"),
            ),
        ],
    )
    def test_second_export_of_the_protocol_fails(
        self, existing, task, said, check_mode
    ):
        """Check mode reported a create; the array refuses it with "Export
        of type NFS for file system already exists."."""
        blade = _blade([existing])
        module, body, login = _run(blade, check_mode=check_mode, name="exp2", **task)
        assert _failed(module) == said
        assert _writes(blade) == []

    def test_names_are_compared_without_regard_to_case(self):
        """The array returns the spelling it stored."""
        blade = _blade([_export(export_name="Exp1", filesystem="FS1")])
        module, body, login = _run(
            blade, check_mode=True, name="exp2", export_policy="nfs1"
        )
        assert _failed(module) == ONE_EXPORT.format(
            "NFS", "fs1", "Exp1", "_array_server"
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_second_export_fails_whatever_else_the_task_lacks(self, check_mode):
        """An export that cannot be created needs no policy and no lookup
        of the file system or of a policy."""
        blade = _blade([_export()])
        module, body, login = _run(blade, check_mode=check_mode, name="exp2")
        assert _failed(module) == ONE_EXPORT.format(
            "NFS", "fs1", "exp1", "_array_server"
        )
        blade.get_file_systems.assert_not_called()
        blade.get_nfs_export_policies.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "existing, task",
        [
            # the other protocol, on the same server
            (_export(**SMB), {"export_policy": "nfs1"}),
            (_export(), {"type": "SMB"}),
            # the same protocol, on another server
            (_export(server="srv1"), {"export_policy": "nfs1"}),
            (_export(), {"server": "srv1", "export_policy": "nfs1"}),
            # another file system, on the same server
            (_export(filesystem="fs2"), {"export_policy": "nfs1"}),
            # the file system of the same name in a realm
            (_export(**IN_REALM), {"export_policy": "nfs1"}),
            (_export(), dict(REALM, export_policy="tenant1::nfs1")),
        ],
    )
    def test_any_other_export_does_not_stop_a_create(self, existing, task, check_mode):
        blade = _blade([existing])
        module, body, login = _run(blade, check_mode=check_mode, name="exp2", **task)
        assert _changed(module) is True
        assert _writes(blade) == ([] if check_mode else ["post_file_system_exports"])

    def test_only_exports_of_the_file_system_count(self):
        """The answer to a filter can hold an export that was not asked for."""
        blade = _blade()
        blade.get_file_system_exports.side_effect = [
            _response(),
            _response(
                [
                    _export(filesystem="fs2"),
                    _export(server="srv1"),
                    _export(**SMB),
                ]
            ),
            _response(),
            _response(),
        ]
        module, body, login = _run(blade, name="exp2", export_policy="nfs1")
        assert _changed(module) is True
        assert _writes(blade) == ["post_file_system_exports"]

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_failed_read_of_the_other_exports_is_reported(self, check_mode):
        blade = _blade()
        blade.get_file_system_exports.side_effect = [
            _response(),
            _error("Internal error.", 500),
            _response(),
        ]
        module, body, login = _run(
            blade, check_mode=check_mode, name="exp2", export_policy="nfs1"
        )
        assert _failed(module) == (
            "Failed to read the NFS exports on server _array_server. Error: "
            "Internal error."
        )
        assert _writes(blade) == []

    def test_lookup_of_the_other_exports_carries_the_context(self):
        blade = _blade()
        module, body, login = _run(
            blade, check_mode=True, export_policy="nfs1", context="array2"
        )
        assert _changed(module) is True
        calls = blade.get_file_system_exports.call_args_list
        assert calls[1][1] == {
            "filter": (
                "member.name='fs1' and policy_type='NFS' and "
                "server.name='_array_server'"
            ),
            "context_names": ["array2"],
        }

    def test_lookup_without_a_context_sends_none(self):
        blade = _blade()
        module, body, login = _run(blade, check_mode=True, export_policy="nfs1")
        assert _changed(module) is True
        calls = blade.get_file_system_exports.call_args_list
        assert "context_names" not in calls[1][1]

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_export_named_as_the_file_system_takes_the_policy(self, check_mode):
        """The export a file system is created with has the name of the file
        system and no policy: the task that names it sets its policy."""
        default = _export(export_name="fs1", policy=None)
        blade = _blade([default])
        module, body, login = _run(
            blade, check_mode=check_mode, name="fs1", export_policy="nfs1"
        )
        assert _changed(module) is True
        if check_mode:
            assert _writes(blade) == []
        else:
            blade.patch_file_system_exports.assert_called_once_with(
                names=["_array_server::NFS::fs1"],
                file_system_export={"policy": {"name": "nfs1"}},
            )

    def test_absent_of_a_missing_export_next_to_another_is_unchanged(self):
        """state=absent creates nothing, so the other export is not looked up."""
        blade = _blade([_export()])
        module, body, login = _run(blade, state="absent", name="exp2")
        assert _changed(module) is False
        assert blade.get_file_system_exports.call_count == 1

    def test_rename_of_a_missing_export_next_to_another_fails_as_before(self):
        blade = _blade([_export(export_name="exp3")])
        module, body, login = _run(blade, rename="exp2")
        assert _failed(module) == NO_EXPORT.format("fs1", "NFS", "_array_server")
        assert _writes(blade) == []


NAME_TAKEN = (
    "Cannot rename export exp1 to {0}: file system {1} has {2} export {3} on "
    "server {4}."
)


class TestRenameOntoTheNameOfAnotherExport:
    """The array names an export by its server, protocol and export name: an
    export is not renamed onto the name that the export of another file
    system has there."""

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "mine, other, task, said",
        [
            (
                _export(),
                _export(export_name="exp2", filesystem="fs2"),
                {},
                NAME_TAKEN.format("exp2", "fs2", "NFS", "exp2", "_array_server"),
            ),
            (
                _export(**SMB),
                _export(export_name="exp2", filesystem="fs2", **SMB),
                {"type": "SMB"},
                NAME_TAKEN.format("exp2", "fs2", "SMB", "exp2", "_array_server"),
            ),
            (
                _export(server="srv1"),
                _export(export_name="exp2", filesystem="fs2", server="srv1"),
                {"server": "srv1"},
                NAME_TAKEN.format("exp2", "fs2", "NFS", "exp2", "srv1"),
            ),
            (
                _export(**IN_REALM),
                _export(
                    export_name="exp2",
                    filesystem="tenant1::fs2",
                    server="tenant1::srv1",
                    policy="tenant1::nfs1",
                ),
                REALM,
                NAME_TAKEN.format(
                    "exp2", "tenant1::fs2", "NFS", "exp2", "tenant1::srv1"
                ),
            ),
        ],
    )
    def test_new_name_of_the_export_of_another_file_system_fails(
        self, mine, other, task, said, check_mode
    ):
        """Check mode reported a rename."""
        blade = _blade([mine, other])
        module, body, login = _run(blade, check_mode=check_mode, rename="exp2", **task)
        assert _failed(module) == said
        assert _writes(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_new_name_in_another_case_is_the_same_name(self, check_mode):
        """The array matches names without regard to case; the message has
        the spelling it stored."""
        blade = _blade([_export(), _export(export_name="Exp2", filesystem="FS2")])
        module, body, login = _run(blade, check_mode=check_mode, rename="EXP2")
        assert _failed(module) == NAME_TAKEN.format(
            "EXP2", "FS2", "NFS", "Exp2", "_array_server"
        )
        assert _writes(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_rename_with_a_new_policy_fails_before_the_policy_is_read(self, check_mode):
        blade = _blade([_export(), _export(export_name="exp2", filesystem="fs2")])
        module, body, login = _run(
            blade, check_mode=check_mode, rename="exp2", export_policy="nfs2"
        )
        assert _failed(module) == NAME_TAKEN.format(
            "exp2", "fs2", "NFS", "exp2", "_array_server"
        )
        blade.get_nfs_export_policies.assert_not_called()
        assert _writes(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "other",
        [
            # on another server
            _export(export_name="exp2", filesystem="fs2", server="srv1"),
            # of the other protocol
            _export(export_name="exp2", filesystem="fs2", **SMB),
            # on a server of a realm
            _export(
                export_name="exp2", filesystem="tenant1::fs2", server="tenant1::srv1"
            ),
        ],
    )
    def test_new_name_on_any_other_export_does_not_stop_a_rename(
        self, other, check_mode
    ):
        blade = _blade([_export(), other])
        module, body, login = _run(blade, check_mode=check_mode, rename="exp2")
        assert _changed(module) is True
        if check_mode:
            assert _writes(blade) == []
        else:
            blade.patch_file_system_exports.assert_called_once_with(
                names=["_array_server::NFS::exp1"],
                file_system_export={"export_name": "exp2"},
            )

    def test_only_an_export_that_has_the_new_name_counts(self):
        """The array reads * in a filter as a pattern, so its answer holds
        the exports that fit: none of them has the new name."""
        blade = _blade([_export(), _export(export_name="exp2", filesystem="fs2")])
        module, body, login = _run(blade, rename="exp*")
        assert _changed(module) is True
        blade.patch_file_system_exports.assert_called_once_with(
            names=["_array_server::NFS::exp1"],
            file_system_export={"export_name": "exp*"},
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_failed_read_of_the_new_name_is_reported(self, check_mode):
        blade = _blade()
        blade.get_file_system_exports.side_effect = [
            _response([_export()]),
            _error("Internal error.", 500),
        ]
        module, body, login = _run(blade, check_mode=check_mode, rename="exp2")
        assert _failed(module) == (
            "Failed to read the NFS exports on server _array_server. Error: "
            "Internal error."
        )
        assert _writes(blade) == []

    def test_lookup_of_the_new_name_carries_the_context(self):
        blade = _blade([_export()])
        module, body, login = _run(
            blade, check_mode=True, rename="exp2", context="array2"
        )
        assert _changed(module) is True
        calls = blade.get_file_system_exports.call_args_list
        assert calls[1][1] == {
            "filter": (
                "export_name='exp2' and policy_type='NFS' and "
                "server.name='_array_server'"
            ),
            "context_names": ["array2"],
        }

    @pytest.mark.parametrize("rename", [None, "", "exp1"])
    def test_no_rename_makes_no_lookup_of_a_new_name(self, rename):
        blade = _blade([_export(), _export(export_name="exp2", filesystem="fs2")])
        module, body, login = _run(blade, rename=rename, export_policy="nfs1")
        assert _changed(module) is False
        assert blade.get_file_system_exports.call_count == 1
        assert _writes(blade) == []


NAME_IN_USE = (
    "Cannot create {0} export exp2 for file system {1}: file system {2} has "
    "{0} export exp2 on server {3}."
)


class TestCreateOntoTheNameOfAnotherExport:
    """The array names an export by its server, protocol and export name: an
    export is not created with the name that the export of another file
    system has there."""

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "other, task, said",
        [
            (
                _export(export_name="exp2", filesystem="fs2"),
                {"export_policy": "nfs1"},
                NAME_IN_USE.format("NFS", "fs1", "fs2", "_array_server"),
            ),
            (
                _export(export_name="exp2", filesystem="fs2", **SMB),
                {"type": "SMB"},
                NAME_IN_USE.format("SMB", "fs1", "fs2", "_array_server"),
            ),
            (
                _export(export_name="exp2", filesystem="fs2", server="srv1"),
                {"server": "srv1", "export_policy": "nfs1"},
                NAME_IN_USE.format("NFS", "fs1", "fs2", "srv1"),
            ),
            (
                _export(
                    export_name="exp2",
                    filesystem="tenant1::fs2",
                    server="tenant1::srv1",
                    policy="tenant1::nfs1",
                ),
                dict(REALM, export_policy="tenant1::nfs1"),
                NAME_IN_USE.format(
                    "NFS", "tenant1::fs1", "tenant1::fs2", "tenant1::srv1"
                ),
            ),
        ],
    )
    def test_name_of_the_export_of_another_file_system_fails(
        self, other, task, said, check_mode
    ):
        """Check mode reported a create."""
        blade = _blade([other])
        module, body, login = _run(blade, check_mode=check_mode, name="exp2", **task)
        assert _failed(module) == said
        assert _writes(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_name_in_another_case_is_the_same_name(self, check_mode):
        """The array matches names without regard to case; the message has
        the spelling it stored."""
        blade = _blade([_export(export_name="Exp2", filesystem="FS2")])
        module, body, login = _run(
            blade, check_mode=check_mode, name="EXP2", export_policy="nfs1"
        )
        assert _failed(module) == (
            "Cannot create NFS export EXP2 for file system fs1: file system "
            "FS2 has NFS export Exp2 on server _array_server."
        )
        assert _writes(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_name_in_use_fails_whatever_else_the_task_lacks(self, check_mode):
        """An export that cannot be created needs no policy and no lookup
        of the file system or of a policy."""
        blade = _blade([_export(export_name="exp2", filesystem="fs2")])
        module, body, login = _run(blade, check_mode=check_mode, name="exp2")
        assert _failed(module) == NAME_IN_USE.format(
            "NFS", "fs1", "fs2", "_array_server"
        )
        blade.get_file_systems.assert_not_called()
        blade.get_nfs_export_policies.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_the_one_export_of_the_file_system_is_named_first(self, check_mode):
        """Both rules apply: the name is not looked up any more."""
        blade = _blade([_export(), _export(export_name="exp2", filesystem="fs2")])
        module, body, login = _run(
            blade, check_mode=check_mode, name="exp2", export_policy="nfs1"
        )
        assert _failed(module) == ONE_EXPORT.format(
            "NFS", "fs1", "exp1", "_array_server"
        )
        assert blade.get_file_system_exports.call_count == 2

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "other, task",
        [
            # the name on another server
            (
                _export(export_name="exp2", filesystem="fs2", server="srv1"),
                {"export_policy": "nfs1"},
            ),
            (
                _export(export_name="exp2", filesystem="fs2"),
                {"server": "srv1", "export_policy": "nfs1"},
            ),
            # the name for the other protocol
            (
                _export(export_name="exp2", filesystem="fs2", **SMB),
                {"export_policy": "nfs1"},
            ),
            (_export(export_name="exp2", filesystem="fs2"), {"type": "SMB"}),
            # the name on a server of a realm, and outside of the realm
            (
                _export(
                    export_name="exp2",
                    filesystem="tenant1::fs2",
                    server="tenant1::srv1",
                ),
                {"export_policy": "nfs1"},
            ),
            (
                _export(export_name="exp2", filesystem="fs2"),
                dict(REALM, export_policy="tenant1::nfs1"),
            ),
            # another name of another file system on the same server
            (
                _export(export_name="exp3", filesystem="fs2"),
                {"export_policy": "nfs1"},
            ),
        ],
    )
    def test_name_on_any_other_export_does_not_stop_a_create(
        self, other, task, check_mode
    ):
        blade = _blade([other])
        module, body, login = _run(blade, check_mode=check_mode, name="exp2", **task)
        assert _changed(module) is True
        assert _writes(blade) == ([] if check_mode else ["post_file_system_exports"])

    def test_only_an_export_that_has_the_name_counts(self):
        """The array reads * in a filter as a pattern, so its answer holds
        the exports that fit: none of them has the name of the task."""
        blade = _blade([_export(export_name="exp2", filesystem="fs2")])
        module, body, login = _run(blade, name="exp*", export_policy="nfs1")
        assert _changed(module) is True
        assert _writes(blade) == ["post_file_system_exports"]
        sent = blade.post_file_system_exports.call_args[1]
        assert sent["file_system_export"]["export_name"] == "exp*"

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_failed_read_of_the_name_is_reported(self, check_mode):
        blade = _blade()
        blade.get_file_system_exports.side_effect = [
            _response(),
            _response(),
            _error("Internal error.", 500),
            _response(),
        ]
        module, body, login = _run(
            blade, check_mode=check_mode, name="exp2", export_policy="nfs1"
        )
        assert _failed(module) == (
            "Failed to read the NFS exports on server _array_server. Error: "
            "Internal error."
        )
        assert _writes(blade) == []

    def test_lookup_of_the_name_carries_the_context(self):
        blade = _blade()
        module, body, login = _run(
            blade, check_mode=True, export_policy="nfs1", context="array2"
        )
        assert _changed(module) is True
        calls = blade.get_file_system_exports.call_args_list
        assert calls[2][1] == {
            "filter": (
                "export_name='exp1' and policy_type='NFS' and "
                "server.name='_array_server'"
            ),
            "context_names": ["array2"],
        }

    def test_lookup_without_a_context_sends_none(self):
        blade = _blade()
        module, body, login = _run(blade, check_mode=True, export_policy="nfs1")
        assert _changed(module) is True
        calls = blade.get_file_system_exports.call_args_list
        assert "context_names" not in calls[2][1]

    def test_existing_export_makes_no_lookup_of_its_name(self):
        """The export of the task exists: its name is its own."""
        blade = _blade([_export(), _export(export_name="exp2", filesystem="fs2")])
        module, body, login = _run(blade, export_policy="nfs1")
        assert _changed(module) is False
        assert blade.get_file_system_exports.call_count == 1

    def test_absent_of_a_name_another_file_system_has_is_unchanged(self):
        """state=absent creates nothing, and the export of the other file
        system is not the export of the task."""
        blade = _blade([_export(export_name="exp2", filesystem="fs2")])
        module, body, login = _run(blade, state="absent", name="exp2")
        assert _changed(module) is False
        assert blade.get_file_system_exports.call_count == 1
        assert _writes(blade) == []


class TestANewNameThatHoldsAQuote:
    """A quote ends the quoted text of a filter, and the array does not read
    a filter with a quote left over ("Syntax error in query."): the lookup
    of a new name that holds one leaves the name out of the filter."""

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_rename_to_a_name_with_a_quote_is_left_to_the_array(self, check_mode):
        """What an export name may hold is the rule of the array."""
        blade = _blade([_export(), _export(export_name="exp2", filesystem="fs2")])
        module, body, login = _run(blade, check_mode=check_mode, rename="exp'2")
        assert _changed(module) is True
        if check_mode:
            assert _writes(blade) == []
        else:
            blade.patch_file_system_exports.assert_called_once_with(
                names=["_array_server::NFS::exp1"],
                file_system_export={"export_name": "exp'2"},
            )

    def test_lookup_leaves_a_name_with_a_quote_out_of_the_filter(self):
        blade = _blade([_export()])
        module, body, login = _run(
            blade, check_mode=True, rename="exp'2", context="array2"
        )
        assert _changed(module) is True
        calls = blade.get_file_system_exports.call_args_list
        assert calls[1][1] == {
            "filter": "policy_type='NFS' and server.name='_array_server'",
            "context_names": ["array2"],
        }

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_name_with_a_quote_of_another_export_fails(self, check_mode):
        """The exports of the protocol on the server are compared by name."""
        blade = _blade(
            [
                _export(),
                _export(export_name="exp2", filesystem="fs2"),
                _export(export_name="Exp'2", filesystem="fs3"),
                _export(export_name="exp'2", filesystem="fs4", server="srv1"),
            ]
        )
        module, body, login = _run(blade, check_mode=check_mode, rename="exp'2")
        assert _failed(module) == NAME_TAKEN.format(
            "exp'2", "fs3", "NFS", "Exp'2", "_array_server"
        )
        assert _writes(blade) == []

    def test_quotes_that_leave_a_filter_readable_change_nothing(self):
        """A new name can hold quotes that make a filter the array reads: it
        is not put into the filter either."""
        new_name = "zz' or export_name='exp2"
        blade = _blade([_export(), _export(export_name="exp2", filesystem="fs2")])
        module, body, login = _run(blade, rename=new_name)
        assert _changed(module) is True
        calls = blade.get_file_system_exports.call_args_list
        assert calls[1][1] == {
            "filter": "policy_type='NFS' and server.name='_array_server'"
        }
        blade.patch_file_system_exports.assert_called_once_with(
            names=["_array_server::NFS::exp1"],
            file_system_export={"export_name": new_name},
        )


OWN_NAME = (
    "rename {0} is not valid: it is the name of the export, {1}, in another "
    "letter case. The array matches export names without regard to case and "
    "does not rename an export to the name it has."
)


class TestRenameToTheOwnNameInAnotherCase:
    """The array matches export names without regard to case and answers
    the rename of an export to its own name in another letter case with
    "Export Name already exists for type NFS within Server _array_server.":
    the task is refused before the array is contacted."""

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "task",
        [
            {},
            {"export_policy": "nfs2"},
            {"type": "SMB"},
            {"server": "srv1"},
            REALM,
        ],
    )
    def test_own_name_in_another_case_fails(self, task, check_mode):
        """Check mode reported a rename."""
        blade = _blade([_export()])
        module, body, login = _run(blade, check_mode=check_mode, rename="EXP1", **task)
        assert _failed(module) == OWN_NAME.format("EXP1", "exp1")
        login.assert_not_called()
        assert blade.method_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_name_of_the_task_in_another_case_than_the_stored_one(self, check_mode):
        """The export is found under any spelling of its name, so the new
        name is compared with the name of the task."""
        blade = _blade([_export()])
        module, body, login = _run(
            blade, check_mode=check_mode, name="Exp1", rename="exp1"
        )
        assert _failed(module) == OWN_NAME.format("exp1", "Exp1")
        login.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_another_name_in_another_case_is_a_rename(self, check_mode):
        blade = _blade([_export()])
        module, body, login = _run(blade, check_mode=check_mode, rename="EXP2")
        assert _changed(module) is True
        if check_mode:
            assert _writes(blade) == []
        else:
            blade.patch_file_system_exports.assert_called_once_with(
                names=["_array_server::NFS::exp1"],
                file_system_export={"export_name": "EXP2"},
            )

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_absent_does_not_use_the_new_name(self, check_mode):
        """state=absent renames nothing: the export is removed as before."""
        blade = _blade([_export()])
        module, body, login = _run(
            blade, check_mode=check_mode, state="absent", rename="EXP1"
        )
        assert _changed(module) is True
        if check_mode:
            assert _writes(blade) == []
        else:
            blade.delete_file_system_exports.assert_called_once_with(
                names=["_array_server::NFS::exp1"]
            )

    def test_new_name_spelled_as_the_name_is_no_rename(self):
        blade = _blade([_export()])
        module, body, login = _run(blade, rename="exp1")
        assert _changed(module) is False
        assert _writes(blade) == []


NO_NAME = (
    "{0} {1!r} is not the name of one object: the array reads a comma as a "
    "separator of names and * as a pattern. Nothing was removed."
)
NOT_A_NAME = {
    "": "it is empty",
    "  ": "it is empty",
    "a\nb": "it holds a control character",
}
NOT_IN_FLEET = (
    "Array array9 named in context is not in the fleet. Error: "
    "Cannot find array in fleet"
)


class TestAbsentNamesOfNoObject:
    """state=absent with a name that no export, file system or server can
    have reports no change, with one warning, before the array is contacted."""

    def test_module_runs_with_the_name_helpers_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        for helper in ("absent_unless_one_object_name", "one_object_name"):
            assert getattr(sys.modules[MOD], helper) is getattr(real_common, helper)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("option", ["name", "filesystem", "server"])
    @pytest.mark.parametrize(
        "value", ["a,b", "exp1,", ",exp1", "exp*", "*", "", "  ", "a\nb"]
    )
    def test_name_of_no_object_ends_the_removal_unchanged(
        self, value, option, check_mode
    ):
        blade = _blade([_export(), _export(server="srv1")])
        task = {"state": "absent", option: value}
        module, body, login = _run(blade, check_mode=check_mode, **task)
        assert _changed(module) is False
        module.exit_json.assert_called_once_with(changed=False)
        if value in NOT_A_NAME:
            said = "{0} {1!r} is not the name of one object: {2}. Nothing was removed."
            said = said.format(option, value, NOT_A_NAME[value])
        else:
            said = NO_NAME.format(option, value)
        module.warn.assert_called_once_with(said)
        login.assert_not_called()
        assert blade.method_calls == []

    @pytest.mark.parametrize(
        "task",
        [{"name": ""}, {"filesystem": "fs1,fs1"}, {"server": "srv*"}],
    )
    def test_only_a_task_that_removes_is_settled_by_its_names(self, task):
        blade = _blade()
        module, body, login = _run(blade, check_mode=True, export_policy="nfs1", **task)
        _failed(module)
        module.warn.assert_not_called()
        login.assert_not_called()


class TestAbsentOfAnExportThatIsNotThere:
    """state=absent reports no change, without a warning, for an export
    that is not there: its server or its file system does not exist, or
    the names of the task cannot go together."""

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("server_missing", SERVER_MISSING)
    @pytest.mark.parametrize(
        "task",
        [
            {"server": "srv9"},
            {"server": "tenant1::srv9", "filesystem": "tenant1::fs1"},
        ],
    )
    def test_missing_server_is_no_change(self, task, server_missing, check_mode):
        """The server is not asked for: the lookup of an export on a server
        the array does not have is answered with no export."""
        blade = _blade([_export()], server_missing=server_missing)
        module, body, login = _run(blade, check_mode=check_mode, state="absent", **task)
        assert _changed(module) is False
        module.warn.assert_not_called()
        blade.get_servers.assert_not_called()
        assert blade.get_file_system_exports.call_count == 1
        assert _writes(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_missing_file_system_is_no_change(self, check_mode):
        blade = _blade([_export()])
        module, body, login = _run(
            blade, check_mode=check_mode, state="absent", filesystem="fs9"
        )
        assert _changed(module) is False
        module.warn.assert_not_called()
        blade.get_file_systems.assert_not_called()
        assert _writes(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_realm_file_system_on_default_server_is_no_change(self, check_mode):
        """An export is in the realm of its file system and of its server,
        so there is no such export. The realm export stays as it is."""
        realm_export = _export(
            filesystem="tenant1::fs1", server="tenant1::srv1", policy="tenant1::nfs1"
        )
        blade = _blade([realm_export, _export()])
        module, body, login = _run(
            blade, check_mode=check_mode, state="absent", filesystem="tenant1::fs1"
        )
        assert _changed(module) is False
        module.warn.assert_not_called()
        assert _writes(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "filesystem, server",
        [
            ("tenant1::fs1", "srv1"),
            ("fs1", "tenant1::srv1"),
            ("tenant2::fs1", "tenant1::srv1"),
        ],
    )
    def test_file_system_and_server_of_two_scopes_is_no_change(
        self, filesystem, server, check_mode
    ):
        realm_export = _export(
            filesystem="tenant1::fs1", server="tenant1::srv1", policy="tenant1::nfs1"
        )
        blade = _blade([realm_export, _export(), _export(server="srv1")])
        module, body, login = _run(
            blade,
            check_mode=check_mode,
            state="absent",
            filesystem=filesystem,
            server=server,
        )
        assert _changed(module) is False
        assert _writes(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_realm_qualified_export_name_is_no_change(self, check_mode):
        """An export name carries no realm, so no export has that name."""
        realm_export = _export(
            filesystem="tenant1::fs1", server="tenant1::srv1", policy="tenant1::nfs1"
        )
        blade = _blade([realm_export])
        module, body, login = _run(
            blade, check_mode=check_mode, state="absent", name="tenant1::exp1", **REALM
        )
        assert _changed(module) is False
        module.warn.assert_not_called()
        assert _writes(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("rename", ["tenant1::exp2", "exp2,exp3", "exp'2", ""])
    def test_rename_is_not_judged(self, rename, check_mode):
        """A removal does not use rename."""
        blade = _blade([_export()])
        module, body, login = _run(
            blade, check_mode=check_mode, state="absent", rename=rename
        )
        assert _changed(module) is True
        module.warn.assert_not_called()
        if check_mode:
            assert _writes(blade) == []
        else:
            blade.delete_file_system_exports.assert_called_once_with(
                names=["_array_server::NFS::exp1"]
            )

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "task",
        [
            {"name": "exp'1"},
            {"name": "exp1'"},
            {"filesystem": "fs'1"},
            {"server": "srv'1"},
            {"name": "e'1", "filesystem": "f'1", "server": "s'1"},
        ],
    )
    def test_quote_in_a_name_is_no_change(self, task, check_mode):
        """The array does not read a filter with a quote left over
        ("Syntax error in query."), which failed the task. The name is left
        out of the filter and compared with the exports the array returns."""
        blade = _blade([_export(), _export(server="srv1")])
        module, body, login = _run(blade, check_mode=check_mode, state="absent", **task)
        assert _changed(module) is False
        module.warn.assert_not_called()
        sent = blade.get_file_system_exports.call_args[1]["filter"]
        for value in task.values():
            assert value not in sent
        assert "policy_type='NFS'" in sent
        assert _writes(blade) == []

    def test_every_name_with_a_quote_leaves_the_protocol_in_the_filter(self):
        blade = _blade([_export()])
        task = {"name": "e'1", "filesystem": "f'1", "server": "s'1"}
        module, body, login = _run(blade, state="absent", **task)
        blade.get_file_system_exports.assert_called_once_with(
            filter="policy_type='NFS'"
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_export_whose_name_holds_a_quote_is_found(self, check_mode):
        """What an export name may hold is the rule of the array: an export
        of that name is removed, and no other export."""
        mine = _export(export_name="exp'1")
        blade = _blade([_export(export_name="exp1", filesystem="fs2"), mine])
        module, body, login = _run(
            blade, check_mode=check_mode, state="absent", name="exp'1"
        )
        assert _changed(module) is True
        if check_mode:
            assert _writes(blade) == []
        else:
            blade.delete_file_system_exports.assert_called_once_with(names=[mine.name])

    def test_quote_in_the_name_of_a_task_that_creates_is_left_to_the_create(self):
        blade = _blade()
        module, body, login = _run(blade, name="exp'1", export_policy="nfs1")
        assert _changed(module) is True
        assert blade.get_file_system_exports.call_args_list[0][1] == {
            "filter": "policy_type='NFS' and member.name='fs1' and "
            "server.name='_array_server'"
        }
        assert _writes(blade) == ["post_file_system_exports"]

    def test_read_refused_for_another_reason_still_fails(self):
        """Only an export that is not there is absent."""
        blade = _blade([_export()])
        blade.get_file_system_exports.side_effect = None
        blade.get_file_system_exports.return_value = _error(
            "Operation not permitted.", 403
        )
        module, body, login = _run(blade, state="absent")
        assert _failed(module) == (
            "Failed to read export exp1 of file system fs1. Error: "
            "Operation not permitted."
        )
        assert _writes(blade) == []

    def test_removal_the_array_refuses_still_fails(self):
        blade = _blade([_export()])
        blade.delete_file_system_exports.return_value = _error("Export is in use.")
        module, body, login = _run(blade, state="absent")
        assert _failed(module) == (
            "Failed to delete export _array_server::NFS::exp1. Error: "
            "Export is in use."
        )


class TestAbsentRemovesTheExportOfTheTask:
    """The export is removed under the name the array returned for it, on
    the array it was read from."""

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "task",
        [
            {"name": " exp1 "},
            {"name": "EXP1", "filesystem": " FS1 ", "server": " _ARRAY_SERVER "},
        ],
    )
    def test_blanks_and_another_letter_case_find_the_export(self, task, check_mode):
        """The array ignores blanks around a name. The module compares the
        names of the task with the export, so it drops them as well."""
        mine = _export()
        blade = _blade([mine, _export(server="srv1"), _export(filesystem="fs2")])
        module, body, login = _run(blade, check_mode=check_mode, state="absent", **task)
        assert _changed(module) is True
        module.warn.assert_not_called()
        assert blade.get_file_system_exports.call_args[1]["filter"] == (
            "export_name='{0}' and policy_type='NFS' and member.name='{1}' and "
            "server.name='{2}'".format(
                task["name"].strip(),
                task.get("filesystem", "fs1").strip(),
                task.get("server", "_array_server").strip(),
            )
        )
        if check_mode:
            assert _writes(blade) == []
        else:
            blade.delete_file_system_exports.assert_called_once_with(names=[mine.name])

    def test_removal_in_a_context_is_sent_to_that_fleet_member(self):
        """The export was read from the fleet member and removed, by its
        name, on the array that received the request."""
        blade = _blade([_export()])
        module, body, login = _run(blade, state="absent", context="array2")
        assert _changed(module) is True
        blade.get_file_system_exports.assert_called_once_with(
            filter="export_name='exp1' and policy_type='NFS' and member.name='fs1' "
            "and server.name='_array_server'",
            context_names=["array2"],
        )
        blade.delete_file_system_exports.assert_called_once_with(
            names=["_array_server::NFS::exp1"], context_names=["array2"]
        )

    def test_removal_on_a_fleet_member_names_the_array_itself(self):
        """Without a context an array of a fleet is asked under its own name."""
        blade = _blade([_export()])
        blade.get_fleets.return_value = _response([_named("fleet1")])
        blade.get_arrays.return_value = _response([_named("array1")])
        module, body, login = _run(blade, state="absent")
        assert _changed(module) is True
        blade.delete_file_system_exports.assert_called_once_with(
            names=["_array_server::NFS::exp1"], context_names=["array1"]
        )

    def test_removal_on_an_array_that_is_in_no_fleet_carries_no_context(self):
        blade = _blade([_export()])
        module, body, login = _run(blade, state="absent")
        blade.delete_file_system_exports.assert_called_once_with(
            names=["_array_server::NFS::exp1"]
        )


class TestContextNotInTheFleet:
    """An array that is not in the fleet, named in context, fails the task
    for every state, with a message that says so."""

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "task",
        [{"state": "absent"}, {"export_policy": "nfs1"}, {"rename": "exp2"}],
    )
    def test_array_that_is_not_in_the_fleet_fails(self, task, check_mode):
        blade = _blade([_export()])
        blade.get_file_system_exports.side_effect = None
        blade.get_file_system_exports.return_value = _error(
            "Cannot find array in fleet"
        )
        module, body, login = _run(
            blade, check_mode=check_mode, context="array9", **task
        )
        assert _failed(module) == NOT_IN_FLEET
        assert _writes(blade) == []

    def test_another_refusal_in_a_context_keeps_its_message(self):
        blade = _blade([_export()])
        blade.get_file_system_exports.side_effect = None
        blade.get_file_system_exports.return_value = _error("Operation not permitted.")
        module, body, login = _run(blade, state="absent", context="array2")
        assert _failed(module) == (
            "Failed to read export exp1 of file system fs1. Error: "
            "Operation not permitted."
        )

    def test_the_same_answer_without_a_context_keeps_its_message(self):
        blade = _blade([_export()])
        blade.get_file_system_exports.side_effect = None
        blade.get_file_system_exports.return_value = _error(
            "Cannot find array in fleet"
        )
        module, body, login = _run(blade, state="absent")
        assert _failed(module) == (
            "Failed to read export exp1 of file system fs1. Error: "
            "Cannot find array in fleet"
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("task", [{"export_policy": "nfs2"}, {"rename": "exp2"}])
    def test_server_lookup_in_a_context_that_is_not_in_the_fleet_fails(
        self, task, check_mode
    ):
        """The server is the first thing a task that creates or changes
        reads on the array named in context."""
        blade = _blade([_export()])
        blade.get_servers.side_effect = None
        blade.get_servers.return_value = _error("Cannot find array in fleet")
        module, body, login = _run(
            blade, check_mode=check_mode, context="array9", **task
        )
        assert _failed(module) == NOT_IN_FLEET
        blade.get_file_system_exports.assert_not_called()
        assert _writes(blade) == []

    def test_server_lookup_refused_without_a_context_keeps_its_message(self):
        blade = _blade([_export()])
        blade.get_servers.side_effect = None
        blade.get_servers.return_value = _error("Cannot find array in fleet")
        module, body, login = _run(blade, export_policy="nfs2")
        assert _failed(module) == (
            "Failed to read server _array_server. Error: Cannot find array in fleet"
        )


# the reads that tell whether the array is in a fleet take no context
FLEET_READS = ("get_fleets", "get_arrays")
EXPORTS_OF = {
    "none": lambda: [],
    "nfs": lambda: [_export()],
    "smb": lambda: [
        _export(
            protocol="SMB",
            policy="_smb_client_allow_everyone",
            share_policy="_smb_share_allow_everyone",
        )
    ],
}
# a task, the exports the array holds, the request the task ends with
EVERY_WRITE = [
    ({"export_policy": "nfs1"}, "none", "post_file_system_exports"),
    ({"type": "SMB"}, "none", "post_file_system_exports"),
    ({"export_policy": "nfs2"}, "nfs", "patch_file_system_exports"),
    ({"rename": "exp2"}, "nfs", "patch_file_system_exports"),
    ({"rename": "exp2", "export_policy": "nfs2"}, "nfs", "patch_file_system_exports"),
    ({"type": "SMB", "share_policy": "share1"}, "smb", "patch_file_system_exports"),
    ({"type": "SMB", "rename": "exp2"}, "smb", "patch_file_system_exports"),
    (
        {"type": "SMB", "rename": "exp2", "share_policy": "share1"},
        "smb",
        "patch_file_system_exports",
    ),
    ({"state": "absent"}, "nfs", "delete_file_system_exports"),
]


def _requests(blade):
    """(method, arguments) of each request of a run, in the order sent,
    without the reads that tell whether the array is in a fleet."""
    return [
        (call[0], call[2]) for call in blade.method_calls if call[0] not in FLEET_READS
    ]


class TestEveryRequestGoesToTheArrayOfTheTask:
    """With a context the export is read, created, changed and removed on
    the fleet member it names: every request carries the context. A change
    of an export, and the lookup of its server, went to the array that
    received the request. A task without a context sends none."""

    @pytest.mark.parametrize("task, exports, write", EVERY_WRITE)
    def test_with_a_context_every_request_carries_it(self, task, exports, write):
        blade = _blade(EXPORTS_OF[exports]())
        module, body, login = _run(blade, context="array2", **task)
        assert _changed(module) is True
        requests = _requests(blade)
        assert requests[-1][0] == write
        assert _writes(blade) == [write]
        assert [
            method
            for method, sent in requests
            if sent.get("context_names") != ["array2"]
        ] == []
        blade.get_fleets.assert_not_called()

    @pytest.mark.parametrize("task, exports, write", EVERY_WRITE)
    def test_without_a_context_no_request_carries_one(self, task, exports, write):
        """An array that is in no fleet refuses a context."""
        blade = _blade(EXPORTS_OF[exports]())
        module, body, login = _run(blade, **task)
        assert _changed(module) is True
        requests = _requests(blade)
        assert requests[-1][0] == write
        assert [method for method, sent in requests if "context_names" in sent] == []

    @pytest.mark.parametrize("task, exports, write", EVERY_WRITE)
    def test_on_a_fleet_member_every_request_names_the_array_itself(
        self, task, exports, write
    ):
        """Without a context an array of a fleet is asked under its own name."""
        blade = _blade(EXPORTS_OF[exports]())
        blade.get_fleets.return_value = _response([_named("fleet1")])
        blade.get_arrays.return_value = _response([_named("array1")])
        module, body, login = _run(blade, **task)
        assert _changed(module) is True
        requests = _requests(blade)
        assert requests[-1][0] == write
        assert [
            method
            for method, sent in requests
            if sent.get("context_names") != ["array1"]
        ] == []
        blade.get_fleets.assert_called_once_with()
        blade.get_arrays.assert_called_once_with()

    @pytest.mark.parametrize("task, exports, write", EVERY_WRITE)
    def test_check_mode_reads_in_the_context_and_writes_nothing(
        self, task, exports, write
    ):
        blade = _blade(EXPORTS_OF[exports]())
        module, body, login = _run(blade, check_mode=True, context="array2", **task)
        assert _changed(module) is True
        assert _writes(blade) == []
        assert [
            method
            for method, sent in _requests(blade)
            if sent.get("context_names") != ["array2"]
        ] == []

    def test_change_in_a_context_is_sent_to_that_fleet_member(self):
        """The export was read from the fleet member and changed, by its
        name, on the array that received the request."""
        blade = _blade([_export()])
        module, body, login = _run(blade, export_policy="nfs2", context="array2")
        assert _changed(module) is True
        blade.patch_file_system_exports.assert_called_once_with(
            names=["_array_server::NFS::exp1"],
            file_system_export={"policy": {"name": "nfs2"}},
            context_names=["array2"],
        )

    def test_change_on_an_array_that_is_in_no_fleet_carries_no_context(self):
        blade = _blade([_export()])
        module, body, login = _run(blade, export_policy="nfs2")
        assert _changed(module) is True
        blade.patch_file_system_exports.assert_called_once_with(
            names=["_array_server::NFS::exp1"],
            file_system_export={"policy": {"name": "nfs2"}},
        )

    def test_server_is_looked_up_on_the_fleet_member(self):
        blade = _blade()
        module, body, login = _run(
            blade,
            check_mode=True,
            export_policy="nfs1",
            server="srv1",
            context="array2",
        )
        assert _changed(module) is True
        blade.get_servers.assert_called_once_with(
            names=["srv1"], context_names=["array2"]
        )

    def test_server_lookup_without_a_context_sends_none(self):
        blade = _blade()
        module, body, login = _run(
            blade, check_mode=True, export_policy="nfs1", server="srv1"
        )
        assert _changed(module) is True
        blade.get_servers.assert_called_once_with(names=["srv1"])


EXPORT_REQUESTS = (
    "get_servers",
    "get_file_system_exports",
    "post_file_system_exports",
    "patch_file_system_exports",
    "delete_file_system_exports",
)


def _array_before_fleets(exports, api_version):
    """A stand-in for the client of an array whose REST version has no fleets.

    As the SDK of such a version, no request takes a context: one that is
    given a context raises the TypeError of an unknown argument. Before REST
    2.16 the client has no request for exports or servers at all.
    """
    blade = _blade(exports)
    blade.get_arrays.return_value = _response([_named("array1")])
    for name in EXPORT_REQUESTS + (
        "get_file_systems",
        "get_nfs_export_policies",
        "get_smb_client_policies",
        "get_smb_share_policies",
    ):
        request = getattr(blade, name)

        def _without_context(
            _name=name,
            _answer=request.side_effect,
            _fixed=request.return_value,
            **kwargs
        ):
            if "context_names" in kwargs:
                raise TypeError(
                    "{0}() got an unexpected keyword argument "
                    "'context_names'".format(_name)
                )
            return _answer(**kwargs) if _answer else _fixed

        request.side_effect = _without_context
    if _version(api_version) < (2, 16):
        for name in EXPORT_REQUESTS:
            delattr(blade, name)
    return blade


class TestContextOnAnArrayWithoutFleets:
    """Below REST 2.17 an array has no fleets and no request takes a context.

    Every request of the task is carried out on the array that receives it.
    A context that names that array asks for just that, and the task is
    carried out with requests that carry no context. A context that names
    another array fails the task, whatever its state and in check mode,
    before anything is read or written.
    """

    NO_FLEET = (
        "Array {0} named in context is not in the fleet. Error: Purity//FB on "
        "array array1 (REST API version {1}) has no fleets, which start with "
        "REST API version 2.17."
    )
    TOO_OLD = "FlashBlade REST version not supported. Minimum version required: 2.16"
    # the task, whether the export exists, the request that changes something
    TASKS = [
        ({"export_policy": "nfs1"}, False, "post_file_system_exports"),
        ({"type": "SMB"}, False, "post_file_system_exports"),
        ({"export_policy": "nfs2"}, True, "patch_file_system_exports"),
        ({"export_policy": "nfs1"}, True, None),
        ({"rename": "exp2"}, True, "patch_file_system_exports"),
        ({"state": "absent"}, True, "delete_file_system_exports"),
        ({"state": "absent"}, False, None),
    ]
    PRESENT = [task for task in TASKS if task[0].get("state") != "absent"]

    @staticmethod
    def _run(task, exists, context, api_version="2.16", check_mode=False):
        blade = _array_before_fleets([_export()] if exists else [], api_version)
        module, body, login = _run(
            blade,
            check_mode=check_mode,
            api_version=api_version,
            context=context,
            **task
        )
        return module, blade

    def test_module_runs_with_the_check_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        assert (
            sys.modules[MOD].fail_if_context_without_fleet
            is real_common.fail_if_context_without_fleet
        )

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("api_version", ["2.15", "2.16"])
    @pytest.mark.parametrize("context", ["array2", "array1,array2", "fleet1"])
    @pytest.mark.parametrize("task,exists,write", TASKS)
    def test_context_that_names_another_array_fails_before_any_request(
        self, task, exists, write, context, api_version, check_mode
    ):
        module, blade = self._run(task, exists, context, api_version, check_mode)
        assert _failed(module) == self.NO_FLEET.format(context, api_version)
        # nothing of the export was read: only the name of the array
        assert blade.mock_calls == [call.get_arrays()]

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("context", ["array1", "ARRAY1", " array1 "])
    @pytest.mark.parametrize("task,exists,write", TASKS)
    def test_context_that_names_the_array_itself_is_carried_out_on_it(
        self, task, exists, write, context, check_mode
    ):
        """What the same task sends without a context, after one read of
        the name of the array. No request is given a context, which the
        client of such an array does not take."""
        module, blade = self._run(task, exists, context, check_mode=check_mode)
        plain, twin = self._run(task, exists, "", check_mode=check_mode)
        assert _changed(module) is bool(write)
        assert module.exit_json.call_args == plain.exit_json.call_args
        assert blade.mock_calls == [call.get_arrays()] + twin.mock_calls
        assert twin.get_arrays.call_count == 0
        assert _writes(blade) == ([write] if write and not check_mode else [])
        for request in blade.mock_calls:
            assert "context_names" not in request[2]

    @pytest.mark.parametrize("api_version", ["2.16", "2.17", "2.30"])
    @pytest.mark.parametrize("task,exists,write", TASKS)
    def test_task_without_a_context_does_not_read_the_name_of_the_array(
        self, task, exists, write, api_version
    ):
        blade = _blade([_export()] if exists else [])
        module, body, login = _run(blade, api_version=api_version, **task)
        assert _changed(module) is bool(write)
        assert blade.get_arrays.call_count == 0
        assert _writes(blade) == ([write] if write else [])
        for request in blade.mock_calls:
            assert "context_names" not in request[2]

    @pytest.mark.parametrize("api_version", ["2.17", "2.24", "2.30"])
    @pytest.mark.parametrize("task,exists,write", TASKS)
    def test_array_with_fleets_is_left_to_answer_for_the_context(
        self, task, exists, write, api_version
    ):
        """Unchanged: from REST 2.17 every request carries the context and
        the name of the array is not read for it."""
        blade = _blade([_export()] if exists else [])
        module, body, login = _run(
            blade, api_version=api_version, context="array2", **task
        )
        assert _changed(module) is bool(write)
        assert blade.get_arrays.call_count == 0
        assert blade.mock_calls
        for request in blade.mock_calls:
            assert request[2]["context_names"] == ["array2"]

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("context", ["", "array1"])
    @pytest.mark.parametrize("task,exists,write", PRESENT)
    def test_array_older_than_exports_fails_with_the_version_it_needs(
        self, task, exists, write, context, check_mode
    ):
        """REST 2.15 has no exports: the client has no request for them."""
        module, blade = self._run(task, exists, context, "2.15", check_mode)
        assert _failed(module) == self.TOO_OLD
        assert blade.mock_calls == ([call.get_arrays()] if context else [])

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("context", ["", "array1", "ARRAY1", " array1 "])
    @pytest.mark.parametrize(
        "task",
        [
            {},
            {"type": "SMB"},
            {"server": "srv1"},
            {"filesystem": "nofs"},
            {"export_policy": "tenant1::nfs1", "rename": "exp2"},
        ],
    )
    def test_removal_on_an_array_older_than_exports_reports_no_change(
        self, task, context, check_mode
    ):
        """REST 2.15 has no exports, and its client no request to ask for
        one, so the export is absent. The task used to end in the
        AttributeError of that client."""
        module, blade = self._run(
            dict(task, state="absent"), False, context, "2.15", check_mode
        )
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_not_called()
        # nothing is asked but the name of the array a context is compared with
        assert blade.mock_calls == ([call.get_arrays()] if context else [])

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("context", ["array2", "array1,array2", "fleet1"])
    def test_removal_for_another_array_fails_on_an_array_older_than_exports(
        self, context, check_mode
    ):
        """Unchanged: such an array cannot be asked about another array."""
        module, blade = self._run(
            {"state": "absent"}, False, context, "2.15", check_mode
        )
        assert _failed(module) == self.NO_FLEET.format(context, "2.15")
        assert blade.mock_calls == [call.get_arrays()]

    @pytest.mark.parametrize("name", ["exp*", "exp1,exp2", "", " "])
    def test_removal_of_what_no_name_names_keeps_its_warning_on_such_an_array(
        self, name
    ):
        """Unchanged: settled by the name alone, before the array is contacted."""
        blade = _array_before_fleets([], "2.15")
        module, body, login = _run(blade, api_version="2.15", state="absent", name=name)
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once()
        login.assert_not_called()
        assert blade.mock_calls == []

    def test_description_says_what_an_array_older_than_exports_does(self):
        text = " ".join(sys.modules[MOD].DOCUMENTATION.split())
        assert (
            "I(state=present) fails on an older array. I(state=absent) reports "
            "no change there, because such an array has no exports." in text
        )

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("answer", ["refused", "empty"])
    @pytest.mark.parametrize("task,exists,write", TASKS)
    def test_name_of_the_array_that_cannot_be_read_fails_the_task(
        self, task, exists, write, answer, check_mode
    ):
        blade = _array_before_fleets([_export()] if exists else [], "2.16")
        blade.get_arrays.return_value = (
            _error("Operation not permitted.") if answer == "refused" else _response()
        )
        module, body, login = _run(
            blade, check_mode=check_mode, api_version="2.16", context="array2", **task
        )
        assert _failed(module) == (
            "Failed to read the name of the array, which context array2 is "
            "compared with. Error: "
            + (
                "Operation not permitted."
                if answer == "refused"
                else "The array returned no name."
            )
        )
        assert blade.mock_calls == [call.get_arrays()]

    @pytest.mark.parametrize("option", ["name", "filesystem", "server"])
    def test_removal_of_what_no_name_names_is_settled_before_the_context(self, option):
        """Unchanged: what the names of the task alone decide comes before
        the array is contacted."""
        blade = _array_before_fleets([_export()], "2.16")
        task = {"state": "absent", "context": "array2", option: "exp*"}
        module, body, login = _run(blade, api_version="2.16", **task)
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once()
        login.assert_not_called()
        assert blade.mock_calls == []

    def test_context_option_says_what_an_array_without_fleets_does(self):
        text = " ".join(sys.modules[MOD].DOCUMENTATION.split())
        assert "(REST API below 2.17) is in no fleet" in text
        assert "unless the context is the name of that array itself" in text


OTHER_PROTOCOL = (
    "A {0} export named {1} already exists on filesystem fs1 server "
    "_array_server. Creating a {2} export in addition rather than modifying "
    "the existing one. One FileSystemExport per protocol per filesystem is "
    "permitted. If this was not intentional, check the `type:` parameter."
)


class TestAQuoteInANameOfATaskThatCreates:
    """state=present with a quote in the export name or the file system

    A quote ends the quoted text of a filter, and a name in parentheses is
    read as a list of names or refused, so such a name is left out of the
    filter of every lookup and compared in the module. The export of that
    name is missing and the task goes on to the create.
    """

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "name",
        ["exp'1", "'", "it's", "x' or export_name='exp1", '("exp1")', "(exp1)"],
    )
    def test_export_name_with_a_quote_is_created(self, name, check_mode):
        blade = _blade([_export("exp1", filesystem="tenant1::fs1")])
        module, body, login = _run(
            blade, check_mode=check_mode, name=name, export_policy="nfs1"
        )

        assert _changed(module) is True
        for read in blade.get_file_system_exports.call_args_list:
            assert "export_name" not in read[1]["filter"]
        if check_mode:
            assert _writes(blade) == []
        else:
            assert _writes(blade) == ["post_file_system_exports"]
            create = blade.post_file_system_exports.call_args[1]
            assert create["file_system_export"]["export_name"] == name
            assert create["member_names"] == ["fs1"]

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_file_system_with_a_quote_fails_for_the_file_system(self, check_mode):
        blade = _blade()
        module, body, login = _run(
            blade, check_mode=check_mode, filesystem="fs'1", export_policy="nfs1"
        )

        msg = _failed(module)
        assert "Syntax error" not in msg
        assert "does not exist" in msg.lower()
        assert blade.get_file_system_exports.call_args_list[0][1] == {
            "filter": "export_name='exp1' and policy_type='NFS' and "
            "server.name='_array_server'"
        }
        assert _writes(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_export_of_the_task_is_not_taken_for_one_with_a_quote(self, check_mode):
        """The lookup without the name answers with the export of the file
        system: it is not the export of the task, and the file system has
        one export of the protocol on the server."""
        blade = _blade([_export()])
        module, body, login = _run(
            blade, check_mode=check_mode, name="exp'1", export_policy="nfs2"
        )

        assert _failed(module).startswith(
            "Cannot create NFS export exp'1: file system fs1 already has NFS "
            "export exp1 on server _array_server"
        )
        assert _writes(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_new_name_with_a_quote_of_a_missing_export(self, check_mode):
        blade = _blade()
        module, body, login = _run(blade, check_mode=check_mode, rename="new'name")

        assert _failed(module).startswith(
            "Cannot rename export exp1 to new'name: file system fs1 has no NFS "
            "export exp1 on server _array_server"
        )
        assert _writes(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ['("exp1")', "(exp1)", '("x","exp1")'])
    def test_absent_with_a_name_in_parentheses_removes_nothing(self, name, check_mode):
        blade = _blade([_export()])
        module, body, login = _run(
            blade, check_mode=check_mode, name=name, state="absent"
        )

        if "," in name:
            # a comma makes a list of names: settled before the array is asked
            module.warn.assert_called_once()
            assert blade.method_calls == []
        else:
            blade.get_file_system_exports.assert_called_once_with(
                filter="policy_type='NFS' and member.name='fs1' and "
                "server.name='_array_server'"
            )
        assert _changed(module) is False
        assert _writes(blade) == []

    @pytest.mark.parametrize("state", ["present", "absent"])
    @pytest.mark.parametrize("name", ["exp1", "EXP1"])
    def test_name_without_a_quote_is_looked_up_with_the_same_filter(self, name, state):
        blade = _blade([_export()])
        module = Mock()
        module.params = {
            "name": name,
            "type": "NFS",
            "filesystem": "fs1",
            "server": "_array_server",
            "state": state,
            "context": "",
        }

        assert get_export(module, blade).export_name == "exp1"
        blade.get_file_system_exports.assert_called_once_with(
            filter="export_name='{0}' and policy_type='NFS' and member.name='fs1'"
            " and server.name='_array_server'".format(name)
        )


class TestTheWarningAboutTheOtherProtocol:
    """The warning is given for an export of the other protocol that has the
    name, the file system and the server of the task, and for no other"""

    def _module(self, **overrides):
        module = Mock()
        module.params = {
            "name": "exp1",
            "type": "NFS",
            "filesystem": "fs1",
            "server": "_array_server",
            "context": "",
        }
        module.params.update(overrides)
        return module

    @pytest.mark.parametrize("name", ["exp1", "EXP1"])
    @pytest.mark.parametrize("protocol, other", [("NFS", "SMB"), ("SMB", "NFS")])
    def test_export_of_the_other_protocol_is_warned_about(self, protocol, other, name):
        blade = _blade([_export(protocol=other)])
        module = self._module(type=protocol, name=name)

        _warn_type_transition(module, blade)

        module.warn.assert_called_once_with(
            OTHER_PROTOCOL.format(other, name, protocol)
        )
        blade.get_file_system_exports.assert_called_once_with(
            filter="export_name='{0}' and policy_type='{1}' and member.name='fs1'"
            " and server.name='_array_server'".format(name, other)
        )

    @pytest.mark.parametrize("name", ["exp*", "*", "e*1"])
    def test_pattern_as_name_does_not_warn_about_another_export(self, name):
        blade = _blade([_export(protocol="SMB")])
        module = self._module(name=name)

        _warn_type_transition(module, blade)

        module.warn.assert_not_called()

    @pytest.mark.parametrize(
        "names",
        [dict(name="exp'1"), dict(filesystem="fs'1"), dict(name="'", filesystem="'")],
    )
    def test_name_with_a_quote_is_left_out_of_the_filter(self, names):
        blade = _blade([_export(protocol="SMB")])
        module = self._module(**names)

        _warn_type_transition(module, blade)

        module.warn.assert_not_called()
        sent = blade.get_file_system_exports.call_args[1]["filter"]
        assert ("export_name" in sent) is ("name" not in names)
        assert ("member.name" in sent) is ("filesystem" not in names)
        assert "policy_type='SMB'" in sent and "server.name='_array_server'" in sent

    def test_refused_read_gives_no_warning(self):
        blade = _blade()
        blade.get_file_system_exports.side_effect = None
        blade.get_file_system_exports.return_value = _error("Operation not permitted.")
        module = self._module()

        _warn_type_transition(module, blade)

        module.warn.assert_not_called()
        module.fail_json.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_create_under_a_pattern_does_not_warn_about_another_export(
        self, check_mode
    ):
        blade = _blade([_export(protocol="SMB")])
        module, body, login = _run(
            blade, check_mode=check_mode, name="exp*", export_policy="nfs1"
        )

        assert _changed(module) is True
        module.warn.assert_not_called()


class TestTheProtocolOfAnExportIsCompared:
    """The export of the task has its protocol as well as its names

    The filter of the lookup names the protocol, and it only narrows the
    answer: an export of the other protocol that an answer holds is not the
    export of the task, although it has its name, file system and server.
    """

    PROTOCOLS = [("NFS", "SMB"), ("SMB", "NFS")]

    def _module(self, **overrides):
        module = Mock()
        module.params = {
            "name": "exp1",
            "type": "NFS",
            "filesystem": "fs1",
            "server": "_array_server",
            "state": "present",
            "context": "",
        }
        module.params.update(overrides)
        return module

    def _answering(self, *exports):
        """An array that answers with these exports whatever the filter says"""
        blade = _blade()
        blade.get_file_system_exports.side_effect = None
        blade.get_file_system_exports.return_value = _response(list(exports))
        return blade

    @pytest.mark.parametrize("protocol, other", PROTOCOLS)
    def test_export_of_the_other_protocol_is_not_the_export_of_the_task(
        self, protocol, other
    ):
        blade = self._answering(_export(protocol=other))

        assert get_export(self._module(type=protocol), blade) is None

    @pytest.mark.parametrize("protocol, other", PROTOCOLS)
    def test_export_of_the_protocol_is_found_behind_one_of_the_other(
        self, protocol, other
    ):
        mine = _export(protocol=protocol)
        blade = self._answering(_export(protocol=other), mine)

        assert get_export(self._module(type=protocol), blade) is mine

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_absent_does_not_remove_the_export_of_the_other_protocol(self, check_mode):
        blade = self._answering(_export(protocol="SMB"))
        module, body, login = _run(blade, check_mode=check_mode, state="absent")

        assert _changed(module) is False
        assert _writes(blade) == []
