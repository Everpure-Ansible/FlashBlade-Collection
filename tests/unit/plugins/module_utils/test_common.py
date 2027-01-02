# Copyright: (c) 2026, Pure Storage Ansible Team <pure-ansible-team@everpuredata.com>
# GNU General Public License v3.0+ (see COPYING.GPLv3 or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Unit tests for common module utilities."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

from unittest.mock import Mock, call, patch

import pytest

from plugins.module_utils.common import (
    _findstr,
    _local_array_or_reason,
    local_array_name,
    poll_until,
    remove_duplicates,
    absent_unless_one_object_name,
    context_not_in_fleet,
    drop_unless_one_object_name,
    fail_if_realm_is_not_shown,
    get_error_message,
    get_filesystem,
    get_rest_api_version,
    human_to_bytes,
    human_to_real,
    one_object_name,
    removed_object_name,
    same_object_name,
    use_removed_object_name,
    wait_for,
)

VERSIONS_FAILED = "Failed to read the REST API versions of the FlashBlade. Error: "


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
        self.headers = None


class PureError(Exception):
    """Stands in for pypureclient.PureError: same name and text."""

    def __init__(self, reason=None):
        self.reason = reason
        super().__init__()

    def __str__(self):
        return "PureError: {0}".format(self.reason)


class FakeClient:
    """A client as the SDK returns it, with no module attached to it.

    ``file_systems`` answers the read by name. ``listing`` answers the read
    by filter; without it that read is answered like the read by name, as
    for a refusal that does not depend on the name.
    """

    def __init__(self, versions=None, file_systems=None, listing=None):
        self.get_versions = Mock(side_effect=self._answer(versions))
        self.get_file_systems = Mock(
            side_effect=self._answer(file_systems, filtered=listing)
        )

    @staticmethod
    def _answer(answer, filtered=None):
        def request(**kwargs):
            reply = answer
            if filtered is not None and "filter" in kwargs:
                reply = filtered
            if isinstance(reply, Exception):
                raise reply
            return reply

        return request


def refused(status_code, message, context=None):
    """The answer of the array to a request it refuses."""
    return ErrorResponse(status_code, [ApiError(context, message)])


def no_message(status_code=403):
    """What the SDK builds for a 403 or 429 answer whose body has no message."""
    return ErrorResponse(status_code, [ApiError(None, None)])


def task_module(**params):
    """Mock module of a task; fail_json ends the task as AnsibleModule does."""
    module = Mock()
    module.params = params
    module.fail_json.side_effect = SystemExit("fail_json called")
    return module


def client_of(module, versions=None, file_systems=None, listing=None):
    """A client as get_system() returns it: it carries the module of the task."""
    client = FakeClient(versions=versions, file_systems=file_systems, listing=listing)
    setattr(client, "_ansible_module", module)
    return client


def failure(module):
    """The message the task failed with."""
    module.fail_json.assert_called_once()
    return module.fail_json.call_args[1]["msg"]


class TestFindstr:
    """Tests for _findstr function."""

    def test_match_found_single_line(self):
        """Test finding match in single line."""
        text = "this is a test line"
        assert _findstr(text, "test") == "this is a test line"

    def test_match_found_multiline(self):
        """Test finding match in multiline text."""
        text = "line1\nline2 target\nline3"
        assert _findstr(text, "target") == "line2 target"

    def test_match_found_first_occurrence(self):
        """Test that first occurrence is returned."""
        text = "line1 match\nline2 match\nline3"
        assert _findstr(text, "match") == "line1 match"

    def test_match_not_found(self):
        """Test that None is returned when match not found."""
        text = "line1\nline2\nline3"
        assert _findstr(text, "missing") is None

    def test_empty_text(self):
        """Test with empty text."""
        assert _findstr("", "test") is None

    def test_empty_match(self):
        """Test with empty match string."""
        text = "line1\nline2"
        # Empty string matches every line, should return first line
        assert _findstr(text, "") == "line1"

    def test_partial_match(self):
        """Test partial string matching."""
        text = "prefix_target_suffix"
        assert _findstr(text, "target") == "prefix_target_suffix"

    def test_case_sensitive(self):
        """Test that matching is case-sensitive."""
        text = "line1 TEST\nline2 test"
        assert _findstr(text, "test") == "line2 test"
        assert _findstr(text, "TEST") == "line1 TEST"


class TestRemoveDuplicates:
    """Tests for remove_duplicates function."""

    def test_no_duplicates(self):
        """Test list with no duplicates."""
        assert remove_duplicates([1, 2, 3, 4]) == [1, 2, 3, 4]

    def test_with_duplicates(self):
        """Test list with duplicates."""
        assert remove_duplicates([1, 2, 2, 3, 1]) == [1, 2, 3]

    def test_preserves_order(self):
        """Test that original order is preserved."""
        assert remove_duplicates([3, 1, 2, 1, 3]) == [3, 1, 2]

    def test_empty_list(self):
        """Test empty list."""
        assert remove_duplicates([]) == []

    def test_all_duplicates(self):
        """Test list where all elements are the same."""
        assert remove_duplicates([1, 1, 1, 1]) == [1]

    def test_strings(self):
        """Test with string elements."""
        assert remove_duplicates(["a", "b", "a", "c"]) == ["a", "b", "c"]

    def test_mixed_types(self):
        """Test with mixed types."""
        assert remove_duplicates([1, "1", 1, "1"]) == [1, "1"]


class TestGetErrorMessage:
    """Tests for get_error_message function."""

    def test_with_error_message(self):
        """Test extracting error message from response."""
        response = Mock()
        error = Mock()
        error.message = "Test error message"
        response.errors = [error]
        assert get_error_message(response) == "Test error message"

    def test_with_multiple_errors(self):
        """Test that first error is returned when multiple exist."""
        response = Mock()
        error1 = Mock()
        error1.message = "First error"
        error2 = Mock()
        error2.message = "Second error"
        response.errors = [error1, error2]
        assert get_error_message(response) == "First error"

    def test_with_empty_errors_list(self):
        """Test with empty errors list."""
        response = Mock()
        response.errors = []
        assert get_error_message(response) == "Unknown error"

    def test_with_no_errors_attribute(self):
        """Test with response that has no errors attribute."""
        response = Mock(spec=[])
        assert get_error_message(response) == "Unknown error"

    def test_with_custom_default(self):
        """Test with custom default message."""
        response = Mock()
        response.errors = []
        assert get_error_message(response, "Custom default") == "Custom default"

    def test_with_none_errors(self):
        """Test with None errors attribute."""
        response = Mock()
        response.errors = None
        assert get_error_message(response) == "Unknown error"

    @pytest.mark.parametrize("status_code", [403, 429])
    def test_error_without_a_message_gives_the_default(self, status_code):
        """An error that has no message is not reported as None."""
        response = no_message(status_code)
        assert get_error_message(response) == "Unknown error"
        assert "Error: {0}".format(get_error_message(response)) != "Error: None"

    def test_error_without_a_message_gives_the_custom_default(self):
        """The default of the caller is used for an error without a message."""
        assert get_error_message(no_message(), "") == ""
        assert get_error_message(no_message(), "Refused") == "Refused"

    def test_empty_message_gives_the_default(self):
        """An empty message says nothing, so the default is returned."""
        assert get_error_message(refused(400, "")) == "Unknown error"

    def test_first_error_that_has_a_message_is_returned(self):
        """An error without a message does not hide the message of a later one."""
        response = ErrorResponse(
            400, [ApiError(None, None), ApiError("fs1", "File system does not exist.")]
        )
        assert get_error_message(response) == "File system does not exist."

    def test_error_entry_without_message_attribute(self):
        """An entry that is not an error object gives the default, no exception."""
        response = ErrorResponse(400, ["Bad request"])
        assert get_error_message(response) == "Unknown error"

    def test_message_of_a_refused_request_is_unchanged(self):
        """The message of the array is returned as it is."""
        response = refused(400, "File system does not exist.", context="fs1")
        assert get_error_message(response) == "File system does not exist."
        assert get_error_message(response, "") == "File system does not exist."

    def test_valid_response_gives_the_default(self):
        """An answer with status 200 has no errors."""
        assert get_error_message(ValidResponse(["fs1"])) == "Unknown error"


class TestGetRestApiVersion:
    """Tests for get_rest_api_version function."""

    def test_highest_version_is_returned(self):
        """The versions are compared as versions, not as text."""
        client = FakeClient(versions=ValidResponse(["1.0", "2.9", "2.10", "2.30"]))
        assert get_rest_api_version(client) == "2.30"
        client = FakeClient(versions=ValidResponse(["2.10", "2.9"]))
        assert get_rest_api_version(client) == "2.10"
        client.get_versions.assert_called_once_with()

    def test_versions_are_read_once_for_the_client_of_a_task(self):
        """A client that carries a module is read like any other client."""
        module = task_module()
        client = client_of(module, versions=ValidResponse(iter(["2.15", "2.16"])))
        assert get_rest_api_version(client) == "2.16"
        client.get_versions.assert_called_once_with()
        module.fail_json.assert_not_called()

    def test_refused_read_fails_the_task(self):
        """A refused read of the versions is a failure with the array's message."""
        module = task_module()
        client = client_of(module, versions=refused(503, "Service unavailable."))
        with pytest.raises(SystemExit):
            get_rest_api_version(client)
        assert failure(module) == VERSIONS_FAILED + "Service unavailable."

    def test_refused_read_without_a_message_fails_the_task(self):
        """A refusal without a message is still a failure, not 'Error: None'."""
        module = task_module()
        client = client_of(module, versions=no_message(429))
        with pytest.raises(SystemExit):
            get_rest_api_version(client)
        assert failure(module) == VERSIONS_FAILED + "Unknown error"

    def test_read_that_raises_fails_the_task(self):
        """An error of the SDK is reported, with its text, by the module."""
        module = task_module()
        client = client_of(module, versions=PureError("Server is busy"))
        with pytest.raises(SystemExit):
            get_rest_api_version(client)
        assert failure(module) == VERSIONS_FAILED + "PureError: Server is busy"

    def test_error_that_does_not_name_itself_is_named(self):
        """An error whose text does not say what it is gets its type."""
        module = task_module()
        client = client_of(module, versions=OSError("Connection reset by peer"))
        with pytest.raises(SystemExit):
            get_rest_api_version(client)
        assert failure(module) == VERSIONS_FAILED + "OSError: Connection reset by peer"

    @pytest.mark.parametrize("items", [[], None], ids=["empty", "none"])
    def test_answer_without_versions_fails_the_task(self, items):
        """An answer that lists no version is a failure, not a traceback."""
        module = task_module()
        client = client_of(module, versions=ValidResponse(items))
        with pytest.raises(SystemExit):
            get_rest_api_version(client)
        assert failure(module) == (
            VERSIONS_FAILED + "The array listed no REST API version."
        )

    def test_module_given_by_the_caller_is_used(self):
        """A caller can name the module for a client it created itself."""
        module = task_module()
        client = FakeClient(versions=refused(503, "Service unavailable."))
        with pytest.raises(SystemExit):
            get_rest_api_version(client, module)
        assert failure(module) == VERSIONS_FAILED + "Service unavailable."

    def test_module_given_by_the_caller_goes_first(self):
        """The module the caller names is used, not the one of the client."""
        login_module = task_module()
        module = task_module()
        client = client_of(login_module, versions=refused(503, "Service unavailable."))
        with pytest.raises(SystemExit):
            get_rest_api_version(client, module)
        assert failure(module) == VERSIONS_FAILED + "Service unavailable."
        login_module.fail_json.assert_not_called()

    def test_refused_read_without_a_module_is_raised_with_the_reason(self):
        """A client the caller created itself: the caller gets the reason."""
        client = FakeClient(versions=refused(503, "Service unavailable."))
        with pytest.raises(ValueError) as raised:
            get_rest_api_version(client)
        assert str(raised.value) == VERSIONS_FAILED + "Service unavailable."

    def test_answer_without_versions_and_without_a_module_is_raised(self):
        """A client the caller created itself: no versions is a ValueError."""
        client = FakeClient(versions=ValidResponse([]))
        with pytest.raises(ValueError) as raised:
            get_rest_api_version(client)
        assert str(raised.value) == (
            VERSIONS_FAILED + "The array listed no REST API version."
        )

    def test_sdk_error_without_a_module_is_raised_unchanged(self):
        """A client the caller created itself: the SDK's error is the caller's."""
        error = PureError("Server is busy")
        client = FakeClient(versions=error)
        with pytest.raises(PureError) as raised:
            get_rest_api_version(client)
        assert raised.value is error


class TestContextNotInFleet:
    """Tests for context_not_in_fleet function."""

    MESSAGE = (
        "Array array9 named in context is not in the fleet. "
        "Error: Cannot find array in fleet"
    )

    def test_answer_of_the_array_is_recognised(self):
        """The answer to a context that names no array of the fleet."""
        response = refused(400, "Cannot find array in fleet", context="array9")
        assert context_not_in_fleet(response, "array9") == self.MESSAGE

    def test_name_is_shown_as_given(self):
        """The array is named as the task named it."""
        response = refused(400, "Cannot find array in fleet", context="Array9")
        assert context_not_in_fleet(response, "Array9") == (
            "Array Array9 named in context is not in the fleet. "
            "Error: Cannot find array in fleet"
        )

    def test_reason_of_the_array_ends_the_message(self):
        """The text of the array is kept as it is, at the end."""
        response = refused(400, "Cannot find array in fleet: not in a fleet")
        assert context_not_in_fleet(response, "array9") == (
            "Array array9 named in context is not in the fleet. "
            "Error: Cannot find array in fleet: not in a fleet"
        )

    @pytest.mark.parametrize(
        "response",
        [
            refused(400, "File system does not exist.", context="fs1"),
            refused(400, "Missing or invalid parameter."),
            no_message(403),
            ErrorResponse(400, []),
            ValidResponse([]),
        ],
        ids=["missing", "parameter", "no_message", "no_error", "valid"],
    )
    def test_other_answers_are_not(self, response):
        """Only the answer the array gives for this case is taken for it."""
        assert context_not_in_fleet(response, "array9") == ""

    @pytest.mark.parametrize("context", [None, ""])
    def test_request_without_a_context(self, context):
        """Without a context there is no array to name."""
        response = refused(400, "Cannot find array in fleet")
        assert context_not_in_fleet(response, context) == ""


class ArrayItem:
    """One array as GET /arrays lists it."""

    def __init__(self, name):
        self.name = name


def array_client(answer):
    """A client that answers the read of the arrays and has nothing else."""
    client = Mock(spec=["get_arrays"])
    client.get_arrays.return_value = answer
    return client


class UnnamedItem:
    """An array as a model lists it that raises for a field the array left
    out: it has no name at all."""


# Answers to the read of the arrays that hold no array, with the reason
NO_ARRAY = [
    (refused(403, "Operation not permitted."), "Operation not permitted."),
    (refused(500, "Internal error."), "Internal error."),
    (refused(503, "Services are restarting."), "Services are restarting."),
    (no_message(403), "Unknown error"),
    (ErrorResponse(500, []), "Unknown error"),
    (ErrorResponse(500, None), "Unknown error"),
    (ValidResponse([]), "the array returned no array."),
    (ValidResponse(None), "the array returned no array."),
    (ValidResponse(iter([])), "the array returned no array."),
]
NO_ARRAY_IDS = [
    "refused",
    "server_error",
    "restarting",
    "no_message",
    "no_error",
    "errors_none",
    "empty",
    "items_none",
    "empty_iterator",
]
# Answers that hold an array without a name, with what stands for the name
NO_NAME = [
    (ValidResponse([ArrayItem(None)]), None),
    (ValidResponse([ArrayItem("")]), ""),
    (ValidResponse([UnnamedItem()]), None),
]
NO_NAME_IDS = ["name_none", "name_blank", "no_name_field"]


class TestLocalArrayName:
    """Tests for local_array_name function."""

    FAILED = "Failed to get the name of the array. Error: {0}"

    @pytest.mark.parametrize("name", ["array1", "Array1", "array-1.example"])
    def test_name_of_the_array_is_returned_as_the_array_gives_it(self, name):
        """One read of the arrays, without arguments."""
        module = task_module(context="")
        client = array_client(ValidResponse([ArrayItem(name)]))
        assert local_array_name(module, client) == name
        module.fail_json.assert_not_called()
        assert client.mock_calls == [call.get_arrays()]

    def test_items_are_read_once(self):
        """The items of an answer are an iterator, which is used up by one
        pass."""
        module = task_module(context="")
        client = array_client(ValidResponse(iter([ArrayItem("array1")])))
        assert local_array_name(module, client) == "array1"

    def test_first_array_of_the_answer_is_the_array(self):
        """The read without arguments lists the array that receives it."""
        module = task_module(context="")
        client = array_client(ValidResponse([ArrayItem("array1"), ArrayItem("array2")]))
        assert local_array_name(module, client) == "array1"

    @pytest.mark.parametrize("answer,reason", NO_ARRAY, ids=NO_ARRAY_IDS)
    def test_read_without_an_array_fails_the_task(self, answer, reason):
        """No traceback: the task fails with the reason."""
        module = task_module(context="")
        client = array_client(answer)
        with pytest.raises(SystemExit):
            local_array_name(module, client)
        module.fail_json.assert_called_once_with(msg=self.FAILED.format(reason))
        assert client.mock_calls == [call.get_arrays()]

    @pytest.mark.parametrize("answer,reason", NO_ARRAY, ids=NO_ARRAY_IDS)
    def test_task_is_failed_once(self, answer, reason):
        """Also where fail_json does not end the task, as in a test."""
        module = Mock()
        module.params = {"context": ""}
        assert local_array_name(module, array_client(answer)) is None
        module.fail_json.assert_called_once_with(msg=self.FAILED.format(reason))

    @pytest.mark.parametrize("answer,given", NO_NAME, ids=NO_NAME_IDS)
    def test_array_without_a_name_gives_no_context(self, answer, given):
        """The task is not failed: what the array gave for its name is
        returned, which is no context. A record that has no such field
        does not end in a traceback."""
        module = task_module(context="")
        client = array_client(answer)
        name = local_array_name(module, client)
        assert name == given and not name
        assert (name is None) == (given is None)
        module.fail_json.assert_not_called()
        assert client.mock_calls == [call.get_arrays()]

    def test_task_is_not_looked_at(self):
        """Whether the name is needed is left to the caller: the options of
        the task are not read."""
        module = Mock(spec=["fail_json"])
        client = array_client(ValidResponse([ArrayItem("array1")]))
        assert local_array_name(module, client) == "array1"

    def test_error_of_the_client_is_not_caught(self):
        """As for every other request of a module."""
        client = Mock(spec=["get_arrays"])
        client.get_arrays.side_effect = PureError("connection refused")
        module = task_module(context="")
        with pytest.raises(PureError):
            local_array_name(module, client)
        module.fail_json.assert_not_called()


class TestLocalArrayOrReason:
    """Tests for _local_array_or_reason function, the read of
    local_array_name."""

    def test_array_comes_with_no_reason(self):
        array = ArrayItem("array1")
        client = array_client(ValidResponse([array, ArrayItem("array2")]))
        assert _local_array_or_reason(client, "no array") == (array, "")
        assert client.mock_calls == [call.get_arrays()]

    @pytest.mark.parametrize("answer,given", NO_NAME, ids=NO_NAME_IDS)
    def test_array_without_a_name_is_an_array(self, answer, given):
        """What a missing name means is left to the caller."""
        client = array_client(answer)
        array, reason = _local_array_or_reason(client, "no array")
        assert reason == ""
        assert getattr(array, "name", None) == given

    @pytest.mark.parametrize(
        "answer,reason",
        [
            (refused(403, "Operation not permitted."), "Operation not permitted."),
            (no_message(403), "Unknown error"),
            (ValidResponse([]), "no array"),
            (ValidResponse(None), "no array"),
        ],
        ids=["refused", "no_message", "empty", "none"],
    )
    def test_reason_is_the_message_of_the_array_or_what_the_caller_says(
        self, answer, reason
    ):
        client = array_client(answer)
        assert _local_array_or_reason(client, "no array") == (None, reason)
        assert client.mock_calls == [call.get_arrays()]


class RealmItem:
    """One realm as GET /realms lists it."""

    def __init__(self, name, destroyed=False):
        self.name = name
        self.destroyed = destroyed


class PagedItems:
    """The items of a listing as the SDK hands them over.

    The SDK fetches the next page when the items are read beyond the page
    it has. Asked for its length, it gives the total the array sent and,
    without one, the length of the page it has.
    """

    def __init__(self, *pages):
        self.pages = list(pages)

    def __len__(self):
        return len(self.pages[0])

    def __iter__(self):
        return iter([item for page in self.pages for item in page])


def realm_client(answer):
    """A client that answers the read of a realm and has nothing else."""
    client = Mock(spec=["get_realms"])
    client.get_realms.return_value = answer
    return client


# What the array answers to the read of a realm that does not exist
NO_REALM = "Realm does not exist."
CONTEXT = {"context_names": ["array2"]}


class TestFailIfRealmIsNotShown:
    """Tests for fail_if_realm_is_not_shown function."""

    WHAT = "Bucket realm1::bucket1"
    HIDDEN = (
        "Bucket realm1::bucket1 cannot be looked up: realm realm1 is not shown "
        "to the identity of this task."
    )
    FAILED = "Failed to get realm realm1. Error: {0}"

    def _read(self, module, client, realm="realm1", api_version="2.30", **kwargs):
        return fail_if_realm_is_not_shown(
            module, client, realm, self.WHAT, api_version, **kwargs
        )

    @pytest.mark.parametrize(
        "answer",
        [ValidResponse([]), ValidResponse(iter([])), ValidResponse(None)],
        ids=["empty", "empty_iterator", "items_none"],
    )
    def test_realm_listed_as_nothing_fails_the_task(self, answer):
        """The object may exist: the task cannot report that it is absent."""
        module = task_module(state="absent")
        client = realm_client(answer)
        with pytest.raises(SystemExit):
            self._read(module, client)
        module.fail_json.assert_called_once_with(msg=self.HIDDEN)
        assert client.mock_calls == [call.get_realms(names=["realm1"])]

    @pytest.mark.parametrize(
        "answer",
        [
            ValidResponse([RealmItem("realm1")]),
            ValidResponse(iter([RealmItem("realm1")])),
            ValidResponse([RealmItem("Realm1")]),
            ValidResponse([RealmItem("realm1", destroyed=True)]),
        ],
        ids=["shown", "iterator", "stored_case", "destroyed"],
    )
    def test_realm_that_is_shown_has_no_such_object(self, answer):
        module = task_module(state="absent")
        client = realm_client(answer)
        assert self._read(module, client) is True
        module.fail_json.assert_not_called()
        assert client.mock_calls == [call.get_realms(names=["realm1"])]

    def test_realm_on_a_later_page_of_the_listing_is_shown(self):
        """The items are read to their end: a first page without the realm
        does not say that the realm is not shown."""
        module = task_module(state="absent")
        client = realm_client(ValidResponse(PagedItems([], [RealmItem("realm1")])))
        assert self._read(module, client) is True
        module.fail_json.assert_not_called()
        assert client.mock_calls == [call.get_realms(names=["realm1"])]

    def test_realm_on_no_page_of_the_listing_fails_the_task(self):
        module = task_module(state="absent")
        client = realm_client(ValidResponse(PagedItems([], [])))
        with pytest.raises(SystemExit):
            self._read(module, client)
        module.fail_json.assert_called_once_with(msg=self.HIDDEN)

    @pytest.mark.parametrize("message", [NO_REALM, "Realm Does Not Exist."])
    def test_realm_that_does_not_exist_has_no_object(self, message):
        """The answer is read without regard to letter case."""
        module = task_module(state="absent")
        client = realm_client(refused(400, message))
        assert self._read(module, client) is True
        module.fail_json.assert_not_called()
        assert client.mock_calls == [call.get_realms(names=["realm1"])]

    @pytest.mark.parametrize(
        "answer,reason",
        [
            (refused(403, "Operation not permitted."), "Operation not permitted."),
            (refused(500, "Internal error."), "Internal error."),
            (refused(503, "Services are restarting."), "Services are restarting."),
            (no_message(403), "Unknown error"),
            (ErrorResponse(500, []), "Unknown error"),
            (ErrorResponse(500, None), "Unknown error"),
        ],
        ids=[
            "refused",
            "server_error",
            "restarting",
            "no_message",
            "no_error",
            "errors_none",
        ],
    )
    def test_refused_read_fails_with_the_message_of_the_array(self, answer, reason):
        """Only "does not exist" says that there is no realm."""
        module = task_module(state="absent")
        client = realm_client(answer)
        with pytest.raises(SystemExit):
            self._read(module, client)
        module.fail_json.assert_called_once_with(msg=self.FAILED.format(reason))
        assert client.mock_calls == [call.get_realms(names=["realm1"])]

    @pytest.mark.parametrize(
        "answer",
        [ValidResponse([]), refused(403, "Operation not permitted.")],
        ids=["hidden", "refused"],
    )
    def test_task_is_failed_once(self, answer):
        """Also where fail_json does not end the task, as in a test."""
        module = Mock()
        assert self._read(module, realm_client(answer)) is False
        module.fail_json.assert_called_once()
        module.exit_json.assert_not_called()

    @pytest.mark.parametrize("realm", ["", None])
    def test_name_without_a_realm_reads_nothing(self, realm):
        """A bare name is not resolved to the realm of the identity."""
        module = task_module(state="absent")
        client = realm_client(ValidResponse([]))
        assert self._read(module, client, realm=realm) is False
        assert self._read(module, client, realm=realm, context_kwargs=CONTEXT) is False
        module.fail_json.assert_not_called()
        assert client.mock_calls == []

    @pytest.mark.parametrize("api_version", ["2.15", "2.16", "2.17", "2.18"])
    @pytest.mark.parametrize("context_kwargs", [None, {}, CONTEXT])
    def test_array_without_realms_is_not_asked_for_one(
        self, api_version, context_kwargs
    ):
        module = task_module(state="absent")
        client = realm_client(ValidResponse([]))
        answer = self._read(
            module, client, api_version=api_version, context_kwargs=context_kwargs
        )
        assert answer is False
        module.fail_json.assert_not_called()
        assert client.mock_calls == []

    @pytest.mark.parametrize("api_version", ["2.19", "2.23", "2.24", "2.30", "2.100"])
    @pytest.mark.parametrize("context_kwargs", [None, {}])
    def test_task_without_a_context_reads_the_realm_from_rest_2_19(
        self, api_version, context_kwargs
    ):
        module = task_module(state="absent")
        client = realm_client(ValidResponse([]))
        with pytest.raises(SystemExit):
            self._read(
                module, client, api_version=api_version, context_kwargs=context_kwargs
            )
        module.fail_json.assert_called_once_with(msg=self.HIDDEN)
        assert client.mock_calls == [call.get_realms(names=["realm1"])]

    @pytest.mark.parametrize("api_version", ["2.19", "2.20", "2.23"])
    def test_read_that_cannot_carry_the_context_is_not_sent(self, api_version):
        """The read of a realm takes a fleet context from REST 2.24: without
        it the realm of another array would be read."""
        module = task_module(state="absent")
        client = realm_client(ValidResponse([]))
        answer = self._read(
            module, client, api_version=api_version, context_kwargs=CONTEXT
        )
        assert answer is False
        module.fail_json.assert_not_called()
        assert client.mock_calls == []

    @pytest.mark.parametrize("api_version", ["2.24", "2.30", "2.100"])
    def test_read_carries_the_context_of_the_task(self, api_version):
        module = task_module(state="absent")
        client = realm_client(ValidResponse([RealmItem("realm1")]))
        context_kwargs = dict(CONTEXT)
        answer = self._read(
            module, client, api_version=api_version, context_kwargs=context_kwargs
        )
        assert answer is True
        assert client.mock_calls == [
            call.get_realms(names=["realm1"], context_names=["array2"])
        ]
        assert context_kwargs == CONTEXT

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_check_mode_and_the_options_of_the_task_are_not_looked_at(self, check_mode):
        """One read and nothing else, so check mode agrees with a real run."""
        module = Mock(spec=["fail_json", "check_mode"])
        module.check_mode = check_mode
        module.fail_json.side_effect = SystemExit("fail_json called")
        client = realm_client(ValidResponse([]))
        with pytest.raises(SystemExit):
            self._read(module, client)
        module.fail_json.assert_called_once_with(msg=self.HIDDEN)

    def test_error_of_the_client_is_not_caught(self):
        """As for every other request of a module."""
        client = Mock(spec=["get_realms"])
        client.get_realms.side_effect = PureError("connection refused")
        module = task_module(state="absent")
        with pytest.raises(PureError):
            self._read(module, client)
        module.fail_json.assert_not_called()


# Values that are the name of one object, with the name they give
ONE_NAME = [
    ("fs1", "fs1"),
    ("FS1", "FS1"),
    ("realm1::fs1", "realm1::fs1"),
    ("account1/bucket1", "account1/bucket1"),
    ("policy1.1", "policy1.1"),
    ("my fs", "my fs"),
    (" fs1", "fs1"),
    ("fs1 ", "fs1"),
    ("  fs1  ", "fs1"),
    ("\tfs1\n", "fs1"),
]
# Values the array reads as a list of names or as a pattern
LIST_OR_PATTERN = [
    "fs1,fs2",
    "fs1, fs2",
    "fs1,",
    ",fs1",
    " fs1 , ",
    ",",
    "fs1,fs2,fs3",
    "fs*",
    "*",
    "*fs1",
    "f*1",
    "realm1::*",
    "account*/bucket1",
    "account1/bucket*",
    "fs*,fs2",
    "fs1,\nfs2",
    "fs1,,",
    ",,fs1,",
    "realm1::fs1,",
    "account1/bucket1 ,",
    "fs*,",
    ",f*1",
    ",,",
    " , ",
]
# Values that hold one name and a comma before or after it, which the array
# drops as an empty entry of a list, with the name they give a removing task
STRAY_COMMA = [
    ("fs1,", "fs1"),
    (",fs1", "fs1"),
    ("fs1,,", "fs1"),
    (" fs1 , ", "fs1"),
    (",,fs1,", "fs1"),
    ("FS1,", "FS1"),
    ("my fs,", "my fs"),
    ("realm1::fs1,", "realm1::fs1"),
    ("account1/bucket1 ,", "account1/bucket1"),
    ("fs1,\n", "fs1"),
]
# Values that are a list of two or more names, a pattern or commas only: the
# name of no object for a removing task too
NO_ONE_NAME = [
    value
    for value in LIST_OR_PATTERN
    if value not in [stray for stray, name in STRAY_COMMA]
]
# Values that hold no name
EMPTY = ["", " ", "   ", "\t", "\n"]
# Values with a control character inside the name
CONTROL_CHARACTER = [
    "fs1\nfs2",
    "fs\t1",
    "fs1\x00",
    "\x1bfs1",
    "fs1\x7f",
    " fs1\r\nfs2 ",
]
# Values that are neither a string nor an option that is not given
NO_STRING = [5, 1.5, True, ["fs1"], ("fs1",), {"name": "fs1"}, b"fs1", Mock()]
LIST_OR_PATTERN_REASON = (
    "the array reads a comma as a separator of names and * as a pattern"
)
NOT_ONE_NAME = "{0} {1!r} is not the name of one object: {2}. Nothing was removed."


def removing_module(check_mode=False, state="absent", **params):
    """Mock module of a task; exit_json ends it as AnsibleModule does."""
    module = Mock()
    module.params = dict(params, state=state)
    module.check_mode = check_mode
    module.exit_json.side_effect = SystemExit("exit_json called")
    module.fail_json.side_effect = SystemExit("fail_json called")
    return module


def ended_unchanged(module, options, **kwargs):
    """Run the check for a task it must end; returns the one warning."""
    with pytest.raises(SystemExit, match="exit_json called"):
        absent_unless_one_object_name(module, options, **kwargs)
    module.exit_json.assert_called_once_with(changed=False)
    module.fail_json.assert_not_called()
    module.warn.assert_called_once()
    return module.warn.call_args[0][0]


class TestOneObjectName:
    """The values that can be the name of one object."""

    @pytest.mark.parametrize("value,name", ONE_NAME)
    def test_name_is_returned_without_white_space_around_it(self, value, name):
        """Letter case and blanks inside a name are kept as given."""
        assert one_object_name(value) == name

    @pytest.mark.parametrize("value", LIST_OR_PATTERN)
    def test_list_or_pattern_is_no_name(self, value):
        """A comma or * anywhere: the array would not read one name."""
        assert one_object_name(value) is None

    @pytest.mark.parametrize("value", EMPTY)
    def test_empty_value_is_no_name(self, value):
        """Nothing is left without the white space around it."""
        assert one_object_name(value) is None

    @pytest.mark.parametrize("value", CONTROL_CHARACTER)
    def test_value_with_a_control_character_is_no_name(self, value):
        """A line break or another control character inside the name."""
        assert one_object_name(value) is None

    def test_option_that_is_not_given_is_no_name(self):
        assert one_object_name(None) is None

    @pytest.mark.parametrize("value", NO_STRING)
    def test_value_that_is_no_string_is_an_error(self, value):
        """It is not taken for a name that no object has: that would report
        an object absent that the task names in another form."""
        with pytest.raises(TypeError, match="is a string, not "):
            one_object_name(value)


class TestRemovedObjectName:
    """The name of the one object that a removing task names."""

    @pytest.mark.parametrize("value,name", STRAY_COMMA)
    def test_stray_comma_is_dropped(self, value, name):
        """The array drops an empty entry of a list of names."""
        assert removed_object_name(value) == name
        assert one_object_name(value) is None

    @pytest.mark.parametrize("value,name", ONE_NAME)
    def test_name_without_a_comma_is_that_name(self, value, name):
        assert removed_object_name(value) == name

    @pytest.mark.parametrize("value", NO_ONE_NAME)
    def test_list_pattern_or_commas_only_is_no_name(self, value):
        """Two or more names, a * next to a stray comma, nothing but commas."""
        assert removed_object_name(value) is None

    @pytest.mark.parametrize("value", EMPTY)
    def test_empty_value_is_no_name(self, value):
        assert removed_object_name(value) is None

    @pytest.mark.parametrize(
        "value", CONTROL_CHARACTER + ["fs1\nfs2,", ",fs\t1", "fs1\x00,,"]
    )
    def test_value_with_a_control_character_is_no_name(self, value):
        """Also next to a stray comma."""
        assert removed_object_name(value) is None

    def test_option_that_is_not_given_is_no_name(self):
        assert removed_object_name(None) is None

    @pytest.mark.parametrize("value", NO_STRING)
    def test_value_that_is_no_string_is_an_error(self, value):
        with pytest.raises(TypeError, match="is a string, not "):
            removed_object_name(value)

    @pytest.mark.parametrize(
        "value",
        [
            "account1,/user1",
            "account1/,user1",
            "realm1,::fs1",
            "realm1::,fs1",
            "fs1,::fs2",
        ],
    )
    def test_comma_inside_a_name_of_several_parts_is_no_name(self, value):
        """The array reads two names: the comma is not next to one name."""
        assert removed_object_name(value) is None

    @pytest.mark.parametrize(
        "value,name",
        [
            (",realm1::fs1", "realm1::fs1"),
            ("account1/user1,,", "account1/user1"),
            ("realm1::,", "realm1::"),
        ],
    )
    def test_stray_comma_is_dropped_from_the_whole_value(self, value, name):
        """What is left is not split: a module checks the parts of a name."""
        assert removed_object_name(value) == name


class TestUseRemovedObjectName:
    """A removing task goes on with the name a stray comma leaves."""

    @pytest.mark.parametrize("value,name", STRAY_COMMA)
    @pytest.mark.parametrize("check_mode", [True, False])
    def test_name_replaces_the_value_of_the_option(self, value, name, check_mode):
        module = removing_module(check_mode=check_mode, name=value, other=value)
        assert use_removed_object_name(module, ["name"]) is None
        assert module.params == {"name": name, "other": value, "state": "absent"}
        assert module.mock_calls == []

    def test_one_option_can_be_named_without_a_list(self):
        module = removing_module(name="fs1,", account=",account1")
        use_removed_object_name(module, "name")
        assert module.params["name"] == "fs1"
        assert module.params["account"] == ",account1"
        use_removed_object_name(module, ["name", "account"])
        assert module.params["account"] == "account1"

    @pytest.mark.parametrize(
        "value",
        [value for value, name in ONE_NAME]
        + NO_ONE_NAME
        + EMPTY
        + CONTROL_CHARACTER
        + ["fs1\nfs2,", None, ["fs1,"], 5],
    )
    def test_any_other_value_is_left_as_it_is(self, value):
        """A name without a comma keeps the white space around it. A value
        that is no string, such as a list option, is no error here."""
        module = removing_module(name=value)
        assert use_removed_object_name(module, ["name"]) is None
        assert module.params == {"name": value, "state": "absent"}
        assert module.mock_calls == []

    def test_nothing_is_reported_and_the_task_is_not_ended(self):
        module = removing_module(name="fs1,", account="a1,a2", policy="p*")
        assert use_removed_object_name(module, ["name", "account", "policy"]) is None
        assert module.mock_calls == []
        assert module.params["name"] == "fs1"
        assert module.params["account"] == "a1,a2"
        assert module.params["policy"] == "p*"

    @pytest.mark.parametrize("state", ["absent", "present"])
    def test_option_that_the_task_does_not_have_is_an_error(self, state):
        module = removing_module(state=state, name="fs1,")
        with pytest.raises(KeyError):
            use_removed_object_name(module, ["nmae"])
        with pytest.raises(KeyError):
            use_removed_object_name(module, "nmae")


class TestAbsentUnlessOneObjectName:
    """A removing task for a value that no object can have as its name."""

    @pytest.mark.parametrize("value,name", ONE_NAME)
    @pytest.mark.parametrize("check_mode", [True, False])
    def test_name_of_one_object_goes_on(self, value, name, check_mode):
        """The task is left alone: nothing is called on the module."""
        module = removing_module(check_mode=check_mode, name=value)
        assert absent_unless_one_object_name(module, ["name"]) is None
        assert module.mock_calls == []
        assert module.params == {"name": value, "state": "absent"}

    @pytest.mark.parametrize("value", NO_ONE_NAME)
    @pytest.mark.parametrize("check_mode", [True, False])
    def test_list_or_pattern_ends_the_task_unchanged(self, value, check_mode):
        """One warning with the option and the value as given, then ok."""
        module = removing_module(check_mode=check_mode, name=value)
        assert ended_unchanged(module, ["name"]) == NOT_ONE_NAME.format(
            "name", value, LIST_OR_PATTERN_REASON
        )
        assert [name for name, args, kwargs in module.mock_calls] == [
            "warn",
            "exit_json",
        ]
        assert module.params == {"name": value, "state": "absent"}

    def test_every_class_of_value_is_in_the_lists_of_these_tests(self):
        """A list of names, a pattern, a pattern with a stray comma and
        commas only end the task. One name with a stray comma does not."""
        for value in ("fs1,fs2", "*", "fs*", "fs*,", ",", ",,", " , "):
            assert value in NO_ONE_NAME
        for value in ("fs1,", ",fs1", "fs1,,", " fs1 , "):
            assert value in LIST_OR_PATTERN
            assert value not in NO_ONE_NAME
            assert value in [stray for stray, name in STRAY_COMMA]

    @pytest.mark.parametrize("value,name", STRAY_COMMA)
    @pytest.mark.parametrize("check_mode", [True, False])
    def test_stray_comma_is_dropped_and_the_task_goes_on(self, value, name, check_mode):
        """The array drops an empty entry of a list: the value is that name,
        and the module goes on with it. No warning is given."""
        module = removing_module(check_mode=check_mode, name=value)
        assert absent_unless_one_object_name(module, ["name"]) is None
        assert module.mock_calls == []
        assert module.params == {"name": name, "state": "absent"}

    def test_stray_comma_is_dropped_in_every_option_named(self):
        module = removing_module(name="fs1,", account=",account1", policy="p1,")
        assert absent_unless_one_object_name(module, ["name", "account"]) is None
        assert absent_unless_one_object_name(module, "policy", skip_empty=True) is None
        assert module.mock_calls == []
        assert module.params == {
            "name": "fs1",
            "account": "account1",
            "policy": "p1",
            "state": "absent",
        }

    def test_stray_comma_is_dropped_before_a_later_value_ends_the_task(self):
        """Every option named has its name, whichever value ends the task."""
        module = removing_module(name="fs1,", account="a1,a2", policy="p1,")
        warning = ended_unchanged(module, ["name", "account", "policy"])
        assert warning.startswith("account 'a1,a2' is not the name of one object: ")
        assert module.params["name"] == "fs1"
        assert module.params["policy"] == "p1"
        assert module.params["account"] == "a1,a2"

    def test_mapping_value_is_checked_as_it_is_given(self):
        """A part of a name is not read as a list: the module drops the stray
        comma of the whole value before it splits it."""
        module = removing_module(name="account1,/user1")
        warning = ended_unchanged(module, {"account": "account1,", "user": "user1"})
        assert warning == NOT_ONE_NAME.format(
            "account", "account1,", LIST_OR_PATTERN_REASON
        )
        assert module.params == {"name": "account1,/user1", "state": "absent"}

    def test_warning_shows_the_value_as_the_task_gives_it(self):
        module = removing_module(name=" fs1 , fs2 ")
        assert ended_unchanged(module, ["name"]) == (
            "name ' fs1 , fs2 ' is not the name of one object: the array reads "
            "a comma as a separator of names and * as a pattern. Nothing was "
            "removed."
        )

    @pytest.mark.parametrize("value", EMPTY)
    def test_empty_value_ends_the_task_unchanged(self, value):
        """Nothing is left without the white space around it."""
        module = removing_module(name=value)
        assert ended_unchanged(module, ["name"]) == NOT_ONE_NAME.format(
            "name", value, "it is empty"
        )

    @pytest.mark.parametrize("value", CONTROL_CHARACTER)
    def test_control_character_ends_the_task_unchanged(self, value):
        """The warning shows the character escaped, not as it is."""
        module = removing_module(name=value)
        warning = ended_unchanged(module, ["name"])
        assert warning == NOT_ONE_NAME.format(
            "name", value, "it holds a control character"
        )
        assert not [char for char in warning if ord(char) < 32 or ord(char) == 127]

    @pytest.mark.parametrize("value", [value for value in EMPTY if value])
    def test_white_space_only_is_not_skipped_as_empty(self, value):
        """Only the empty string itself can stand for an option not given."""
        module = removing_module(name=value)
        assert ended_unchanged(
            module, ["name"], skip_empty=True
        ) == NOT_ONE_NAME.format("name", value, "it is empty")

    def test_empty_string_is_not_given_when_it_is_skipped(self):
        """For an option whose empty value addresses a default or nothing."""
        module = removing_module(name="fs1", account="")
        assert (
            absent_unless_one_object_name(module, ["name", "account"], skip_empty=True)
            is None
        )
        assert module.mock_calls == []

    def test_empty_string_ends_the_task_by_default(self):
        module = removing_module(name="fs1", account="")
        warning = ended_unchanged(module, ["name", "account"])
        assert warning.startswith("account '' is not the name of one object: ")

    def test_option_that_is_none_is_not_given(self):
        module = removing_module(name="fs1", policy=None, realm=None)
        assert (
            absent_unless_one_object_name(module, ["name", "policy", "realm"]) is None
        )
        assert module.mock_calls == []

    def test_only_the_options_named_are_checked(self):
        module = removing_module(name="fs1", rules="rule1,rule2", client="*")
        assert absent_unless_one_object_name(module, ["name"]) is None
        assert module.mock_calls == []

    def test_one_option_can_be_named_without_a_list(self):
        module = removing_module(name="fs*")
        assert ended_unchanged(module, "name").startswith("name 'fs*' is not ")
        assert absent_unless_one_object_name(removing_module(name="fs1"), "name") is (
            None
        )

    def test_first_value_that_is_no_name_is_the_one_reported(self):
        """One warning, also when several values are no name."""
        module = removing_module(name="fs1", policy="p1,p2", realm="r*")
        warning = ended_unchanged(module, ["name", "policy", "realm"])
        assert warning.startswith("policy 'p1,p2' is not the name of one object: ")
        module = removing_module(name="fs1", policy="p1,p2", realm="r*")
        warning = ended_unchanged(module, ["realm", "policy", "name"])
        assert warning.startswith("realm 'r*' is not the name of one object: ")

    def test_mapping_gives_the_values_to_check(self):
        """A value that the task holds in another form than module.params."""
        module = removing_module(name="account1/user1")
        assert (
            absent_unless_one_object_name(
                module, {"account": "account1", "user": "user1"}
            )
            is None
        )
        assert module.mock_calls == []
        module = removing_module(name="account1/")
        warning = ended_unchanged(module, {"account": "account1", "user": ""})
        assert warning.startswith("user '' is not the name of one object: ")

    def test_mapping_value_that_is_none_is_not_given(self):
        module = removing_module()
        assert absent_unless_one_object_name(module, {"name": None}) is None
        assert absent_unless_one_object_name(module, {"name": ""}, skip_empty=True) is (
            None
        )
        assert module.mock_calls == []

    @pytest.mark.parametrize("value", NO_STRING)
    def test_value_that_is_no_string_is_an_error(self, value):
        """A list is not checked entry by entry and nothing is reported ok."""
        module = removing_module(members=value)
        with pytest.raises(TypeError, match="is a string, not "):
            absent_unless_one_object_name(module, ["members"])
        assert module.mock_calls == []

    @pytest.mark.parametrize("state", ["absent", "present"])
    def test_option_that_the_task_does_not_have_is_an_error(self, state):
        """A misspelled option name does not pass as an option not given."""
        module = removing_module(state=state, name="fs1")
        with pytest.raises(KeyError):
            absent_unless_one_object_name(module, ["nmae"])
        with pytest.raises(KeyError):
            absent_unless_one_object_name(module, "nmae")

    def test_nothing_follows_an_exit_that_returns(self):
        """One warning and one result, also for a module that does not exit."""
        module = Mock()
        module.params = {"state": "absent", "name": "a,b", "policy": "p*"}
        assert absent_unless_one_object_name(module, ["name", "policy"]) is None
        module.warn.assert_called_once()
        module.exit_json.assert_called_once_with(changed=False)

    def test_no_client_is_needed(self):
        """Only the module is used: the array is not contacted."""
        module = Mock(spec=["params", "warn", "exit_json"])
        module.params = {"state": "absent", "name": "fs*"}
        module.exit_json.side_effect = SystemExit("exit_json called")
        with pytest.raises(SystemExit):
            absent_unless_one_object_name(module, ["name"])


class TestRemovingTask:
    """Only a task that removes is ended or has entries left out."""

    @pytest.mark.parametrize(
        "state", ["present", "import", "export", "rotate", "test", "copy", None]
    )
    @pytest.mark.parametrize(
        "value", ["fs1,fs2", "fs*", "", "fs1\nfs2", "fs1,", ",fs1", "fs1,,", " fs1 , "]
    )
    def test_task_that_does_not_remove_is_left_alone(self, state, value):
        """By default only state=absent removes. A stray comma stays too."""
        module = removing_module(state=state, name=value, members=[value, "m1"])
        assert absent_unless_one_object_name(module, ["name"]) is None
        assert use_removed_object_name(module, ["name"]) is None
        assert drop_unless_one_object_name(module, "members") == [value, "m1"]
        assert module.mock_calls == []
        assert module.params == {
            "name": value,
            "members": [value, "m1"],
            "state": state,
        }

    def test_task_without_a_state_is_left_alone(self):
        module = Mock()
        module.params = {"name": "fs*", "members": ["m*"]}
        assert absent_unless_one_object_name(module, ["name"]) is None
        assert drop_unless_one_object_name(module, "members") == ["m*"]
        assert module.mock_calls == []

    @pytest.mark.parametrize("state", ["present", "remove_key", None])
    def test_module_says_that_another_state_or_option_removes(self, state):
        """For a removal that is not state=absent."""
        module = removing_module(state=state, name="fs*", members=["m*", "m1"])
        warning = ended_unchanged(module, ["name"], removing=True)
        assert warning.startswith("name 'fs*' is not the name of one object: ")
        module = removing_module(state=state, name="fs*", members=["m*", "m1"])
        assert drop_unless_one_object_name(module, "members", removing=True) == ["m1"]
        module.warn.assert_called_once()

    @pytest.mark.parametrize("state", ["present", "remove_key", None])
    def test_stray_comma_is_dropped_where_the_module_says_the_task_removes(self, state):
        module = removing_module(state=state, name="fs1,", key=",k1", members=["m1,"])
        assert absent_unless_one_object_name(module, ["name"], removing=True) is None
        assert use_removed_object_name(module, "key", removing=True) is None
        assert drop_unless_one_object_name(module, "members", removing=True) == ["m1"]
        assert module.mock_calls == []
        assert module.params["name"] == "fs1"
        assert module.params["key"] == "k1"

    def test_module_says_that_state_absent_does_not_remove_what_is_named(self):
        module = removing_module(name="fs*", members=["m*", "m1"])
        assert absent_unless_one_object_name(module, ["name"], removing=False) is None
        assert drop_unless_one_object_name(module, "members", removing=False) == [
            "m*",
            "m1",
        ]
        assert module.mock_calls == []

    def test_stray_comma_stays_where_state_absent_does_not_remove_what_is_named(self):
        module = removing_module(name="fs1,", members=["m1,"])
        assert absent_unless_one_object_name(module, ["name"], removing=False) is None
        assert use_removed_object_name(module, ["name"], removing=False) is None
        assert drop_unless_one_object_name(module, "members", removing=False) == ["m1,"]
        assert module.mock_calls == []
        assert module.params["name"] == "fs1,"


class TestDropUnlessOneObjectName:
    """The names a removing task lists in one option."""

    def test_names_are_returned_without_white_space_around_them(self):
        module = removing_module(members=["m1", " M2 ", "realm1::m3", "m4\n"])
        assert drop_unless_one_object_name(module, "members") == [
            "m1",
            "M2",
            "realm1::m3",
            "m4",
        ]
        assert module.mock_calls == []
        assert module.params["members"] == ["m1", " M2 ", "realm1::m3", "m4\n"]

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_entries_that_are_no_name_are_left_out_with_one_warning(self, check_mode):
        """The other entries stay, in the order given; the task goes on."""
        module = removing_module(
            check_mode=check_mode,
            members=["m1", "m2,m3", "", "m*", " m4 ", "  ", "m5\nm6", "m7*,", ","],
        )
        assert drop_unless_one_object_name(module, "members") == ["m1", "m4"]
        module.warn.assert_called_once_with(
            "members entries left out, none is the name of one object: "
            "'m2,m3', 'm*', 'm7*,', ',' (the array reads a comma as a separator "
            "of names and * as a pattern); '', '  ' (it is empty); 'm5\\nm6' (it "
            "holds a control character). Nothing was removed for them."
        )
        module.exit_json.assert_not_called()
        module.fail_json.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_entry_with_a_stray_comma_is_the_name_next_to_the_comma(self, check_mode):
        """The array drops an empty entry of a list: no warning for it."""
        members = ["m1", "m7,", ",m8", "m9,,", " m10 , ", "realm1::m11,"]
        module = removing_module(check_mode=check_mode, members=list(members))
        assert drop_unless_one_object_name(module, "members") == [
            "m1",
            "m7",
            "m8",
            "m9",
            "m10",
            "realm1::m11",
        ]
        assert module.mock_calls == []
        assert module.params["members"] == members

    def test_entry_with_a_stray_comma_stays_next_to_entries_left_out(self):
        module = removing_module(members=["m1,", "m2,m3", "m4"])
        assert drop_unless_one_object_name(module, "members") == ["m1", "m4"]
        module.warn.assert_called_once_with(
            "members entries left out, none is the name of one object: 'm2,m3' "
            "(the array reads a comma as a separator of names and * as a "
            "pattern). Nothing was removed for them."
        )

    def test_no_entry_that_is_a_name_leaves_an_empty_list(self):
        """The caller reports no change for it."""
        module = removing_module(members=["m*", "m1,m2"])
        assert drop_unless_one_object_name(module, "members") == []
        module.warn.assert_called_once()
        module.exit_json.assert_not_called()

    def test_entry_that_is_none_is_left_out(self):
        module = removing_module(members=["m1", None])
        assert drop_unless_one_object_name(module, "members") == ["m1"]
        module.warn.assert_called_once_with(
            "members entries left out, none is the name of one object: None "
            "(it is empty). Nothing was removed for them."
        )

    def test_option_that_is_not_given_stays_none(self):
        """Not given is not the same as a list without a name."""
        module = removing_module(members=None)
        assert drop_unless_one_object_name(module, "members") is None
        assert module.mock_calls == []

    def test_empty_list_stays_empty(self):
        module = removing_module(members=[])
        assert drop_unless_one_object_name(module, "members") == []
        assert module.mock_calls == []

    def test_values_can_be_given_in_another_form_than_the_task_holds(self):
        module = removing_module(members="ignored")
        assert drop_unless_one_object_name(module, "members", values=("m1", "m*")) == [
            "m1"
        ]
        assert module.warn.call_args[0][0].startswith(
            "members entries left out, none is the name of one object: 'm*' ("
        )

    @pytest.mark.parametrize("value", ["m1,m2", "m1", 5, {"m1": "m2"}])
    def test_value_that_is_no_list_is_an_error(self, value):
        """A string of names is not split: the module says what its option is."""
        module = removing_module(members=value)
        with pytest.raises(TypeError, match="members is a list of names, not "):
            drop_unless_one_object_name(module, "members")
        assert module.mock_calls == []

    @pytest.mark.parametrize("value", [5, ["m2"], {"name": "m2"}, Mock()])
    def test_entry_that_is_no_string_is_an_error(self, value):
        module = removing_module(members=["m1", value])
        with pytest.raises(TypeError, match="is a string, not "):
            drop_unless_one_object_name(module, "members")
        assert module.mock_calls == []

    def test_option_that_the_task_does_not_have_is_an_error(self):
        module = removing_module(members=["m1"])
        with pytest.raises(KeyError):
            drop_unless_one_object_name(module, "memebrs")


class TestSameObjectName:
    """Names that the array takes for the same object."""

    @pytest.mark.parametrize(
        "given,stored",
        [
            ("fs1", "fs1"),
            ("FS1", "fs1"),
            ("fs1", "Fs1"),
            (" fs1 ", "fs1"),
            ("fs1", "\tFS1\n"),
            ("Realm1::FS1", "realm1::fs1"),
            ("account1/Bucket1", "ACCOUNT1/bucket1"),
        ],
    )
    def test_same_name(self, given, stored):
        """Letter case and white space around a name aside."""
        assert same_object_name(given, stored) is True
        assert same_object_name(stored, given) is True

    @pytest.mark.parametrize(
        "given,stored",
        [
            ("fs1", "fs2"),
            ("fs1", "fs11"),
            ("fs1", "realm1::fs1"),
            ("fs 1", "fs1"),
            ("fs1", "fs1,"),
            ("fs1", "fs*"),
            ("fs1", "*"),
        ],
    )
    def test_another_name(self, given, stored):
        """No list and no pattern is read into either name."""
        assert same_object_name(given, stored) is False
        assert same_object_name(stored, given) is False

    @pytest.mark.parametrize(
        "given,stored",
        [(None, None), (None, "fs1"), ("", ""), (" ", ""), ("", "fs1"), (" ", " ")],
    )
    def test_no_name_is_the_same_as_nothing(self, given, stored):
        """An item without a name is never the object a task names."""
        assert same_object_name(given, stored) is False
        assert same_object_name(stored, given) is False

    def test_stored_item_is_found_among_the_items_of_a_read(self):
        """The use it is made for: the item to remove under its stored name."""
        items = [Mock(), Mock(), Mock()]
        for item, name in zip(items, ["fs10", "FS1", "fs2"]):
            item.name = name
        found = [item for item in items if same_object_name(item.name, " fs1 ")]
        assert [item.name for item in found] == ["FS1"]


class TestGetFilesystem:
    """Tests for get_filesystem function."""

    VERSIONS = ["2.0", "2.16", "2.17", "2.30"]

    def client(self, module, file_systems, versions=None, listing=None):
        return client_of(
            module,
            versions=versions or ValidResponse(self.VERSIONS),
            file_systems=file_systems,
            listing=listing,
        )

    def test_filesystem_is_returned(self):
        """The filesystem the array answers with is returned."""
        module = task_module(name="fs1", context=None)
        fsys = Mock()
        client = self.client(module, ValidResponse([fsys]))
        assert get_filesystem(module, client) is fsys
        client.get_file_systems.assert_called_once_with(names=["fs1"])
        module.fail_json.assert_not_called()

    def test_filesystem_is_read_without_a_context_option(self):
        """A module that has no context option reads without one."""
        module = task_module(name="realm1::fs1")
        fsys = Mock()
        client = self.client(module, ValidResponse(iter([fsys])))
        assert get_filesystem(module, client) is fsys
        client.get_file_systems.assert_called_once_with(names=["realm1::fs1"])

    def test_context_is_sent_where_the_array_takes_one(self):
        """With REST 2.17 the context of the task is part of the read."""
        module = task_module(name="fs1", context="array1")
        fsys = Mock()
        client = self.client(module, ValidResponse([fsys]))
        assert get_filesystem(module, client) is fsys
        client.get_file_systems.assert_called_once_with(
            names=["fs1"], context_names=["array1"]
        )

    def test_context_is_not_sent_to_an_older_array(self):
        """Before REST 2.17 the read carries no context."""
        module = task_module(name="fs1", context="array1")
        fsys = Mock()
        client = self.client(
            module, ValidResponse([fsys]), versions=ValidResponse(["2.15", "2.16"])
        )
        assert get_filesystem(module, client) is fsys
        client.get_file_systems.assert_called_once_with(names=["fs1"])

    @pytest.mark.parametrize(
        "message",
        ["File system does not exist.", "FILE SYSTEM DOES NOT EXIST"],
        ids=["as_the_array_words_it", "other_letter_case"],
    )
    def test_missing_filesystem_is_none(self, message):
        """Only 'does not exist' means that the filesystem is absent."""
        module = task_module(name="fs1", context=None)
        client = self.client(module, refused(400, message, context="fs1"))
        assert get_filesystem(module, client) is None
        module.fail_json.assert_not_called()

    def test_empty_answer_is_none(self):
        """An answer with status 200 and no item means absent as well."""
        module = task_module(name="fs1", context=None)
        client = self.client(module, ValidResponse([]))
        assert get_filesystem(module, client) is None
        module.fail_json.assert_not_called()

    def test_missing_filesystem_is_read_once(self):
        """The answer 'does not exist' is final: no second read follows it."""
        module = task_module(name="fs1", context=None)
        client = self.client(
            module, refused(400, "File system does not exist.", context="fs1")
        )
        assert get_filesystem(module, client) is None
        client.get_file_systems.assert_called_once_with(names=["fs1"])

    @pytest.mark.parametrize(
        "status_code, message",
        [
            (403, "Operation not permitted."),
            (500, "Internal server error."),
            (503, "Services are restarting."),
        ],
        ids=["permission", "server", "restarting"],
    )
    def test_refused_read_fails_the_task(self, status_code, message):
        """A refusal is no proof of absence: the array's message is reported."""
        module = task_module(name="fs1", context=None)
        client = self.client(module, refused(status_code, message))
        with pytest.raises(SystemExit):
            get_filesystem(module, client)
        assert failure(module) == (
            "Failed to read filesystem fs1. Error: {0}".format(message)
        )
        # the listing by filter was refused as well, so nothing proves absence
        assert client.get_file_systems.call_args_list == [
            call(names=["fs1"]),
            call(filter="name='fs1'"),
        ]

    def test_refused_read_without_a_message_fails_the_task(self):
        """A refusal without a message is not taken for an absent filesystem."""
        module = task_module(name="fs1", context=None)
        client = self.client(module, no_message(403))
        with pytest.raises(SystemExit):
            get_filesystem(module, client)
        assert failure(module) == "Failed to read filesystem fs1. Error: Unknown error"

    def test_refused_read_with_a_context_lists_in_that_context(self):
        """The listing that could prove absence is read in the same context."""
        module = task_module(name="fs1", context="array2")
        client = self.client(module, refused(503, "Services are restarting."))
        with pytest.raises(SystemExit):
            get_filesystem(module, client)
        assert failure(module) == (
            "Failed to read filesystem fs1. Error: Services are restarting."
        )
        assert client.get_file_systems.call_args_list == [
            call(names=["fs1"], context_names=["array2"]),
            call(filter="name='fs1'", context_names=["array2"]),
        ]

    @pytest.mark.parametrize("context", ["array9", "ARRAY9"])
    def test_context_that_names_no_array_of_the_fleet(self, context):
        """The task says that the array named in context is not in the fleet."""
        module = task_module(name="fs1", context=context)
        client = self.client(
            module, refused(400, "Cannot find array in fleet", context=context)
        )
        with pytest.raises(SystemExit):
            get_filesystem(module, client)
        assert failure(module) == (
            "Array {0} named in context is not in the fleet. "
            "Error: Cannot find array in fleet".format(context)
        )
        # the answer is final: no listing is asked for
        client.get_file_systems.assert_called_once_with(
            names=["fs1"], context_names=[context]
        )

    def test_context_is_not_blamed_for_another_refusal(self):
        """A refusal for another reason keeps the message of the array."""
        module = task_module(name="fs1", context="array2")
        client = self.client(module, refused(400, "Operation failed."))
        with pytest.raises(SystemExit):
            get_filesystem(module, client)
        assert (
            failure(module) == "Failed to read filesystem fs1. Error: Operation failed."
        )

    def test_context_is_not_blamed_when_none_was_sent(self):
        """Before REST 2.17 no context is sent, so none is named."""
        module = task_module(name="fs1", context="array9")
        client = self.client(
            module,
            refused(400, "Cannot find array in fleet"),
            versions=ValidResponse(["2.15", "2.16"]),
        )
        with pytest.raises(SystemExit):
            get_filesystem(module, client)
        assert failure(module) == (
            "Failed to read filesystem fs1. Error: Cannot find array in fleet"
        )

    @pytest.mark.parametrize(
        "name, message",
        [
            ("fs*", "File system was not found."),
            ("", "Missing or invalid parameter."),
        ],
        ids=["pattern_without_a_match", "empty_name"],
    )
    def test_refusal_with_an_empty_listing_is_none(self, name, message):
        """A name the array does not read as one name: the listing decides."""
        module = task_module(name=name, context=None)
        client = self.client(
            module, refused(400, message, context=name), listing=ValidResponse([])
        )
        assert get_filesystem(module, client) is None
        module.fail_json.assert_not_called()
        assert client.get_file_systems.call_args_list == [
            call(names=[name]),
            call(filter="name='{0}'".format(name)),
        ]

    def test_other_wording_for_a_missing_filesystem_is_none(self):
        """Absence does not hang on the wording: an empty listing proves it.

        The wording here is made up; it stands for a release that answers a
        missing name in words of its own.
        """
        module = task_module(name="fs1", context=None)
        client = self.client(
            module,
            refused(400, "No such file system.", context="fs1"),
            listing=ValidResponse(iter([])),
        )
        assert get_filesystem(module, client) is None
        module.fail_json.assert_not_called()

    def test_refusal_is_reported_when_the_listing_holds_the_filesystem(self):
        """A filesystem that is listed is not absent: the refusal is reported."""
        module = task_module(name="fs1", context=None)
        client = self.client(
            module,
            refused(400, "Operation failed.", context="fs1"),
            listing=ValidResponse([Mock()]),
        )
        with pytest.raises(SystemExit):
            get_filesystem(module, client)
        assert (
            failure(module) == "Failed to read filesystem fs1. Error: Operation failed."
        )

    def test_refusal_of_the_read_by_name_is_the_one_reported(self):
        """The message of the task is that of the read by name."""
        module = task_module(name="fs1", context=None)
        client = self.client(
            module,
            refused(400, "Operation failed.", context="fs1"),
            listing=refused(500, "Internal server error."),
        )
        with pytest.raises(SystemExit):
            get_filesystem(module, client)
        assert (
            failure(module) == "Failed to read filesystem fs1. Error: Operation failed."
        )

    @pytest.mark.parametrize("name", ["fs'1", "fs\\1"], ids=["quote", "backslash"])
    def test_name_that_no_filter_can_hold_is_not_listed(self, name):
        """Such a name is read by name only and its refusal is reported."""
        module = task_module(name=name, context=None)
        client = self.client(
            module, refused(400, "Operation failed."), listing=ValidResponse([])
        )
        with pytest.raises(SystemExit):
            get_filesystem(module, client)
        assert failure(module) == (
            "Failed to read filesystem {0}. Error: Operation failed.".format(name)
        )
        client.get_file_systems.assert_called_once_with(names=[name])

    def test_refused_versions_read_fails_the_task(self):
        """The versions read before the filesystem is checked too."""
        module = task_module(name="fs1", context="array1")
        client = self.client(
            module, ValidResponse([Mock()]), versions=refused(503, "Service busy.")
        )
        with pytest.raises(SystemExit):
            get_filesystem(module, client)
        assert failure(module) == VERSIONS_FAILED + "Service busy."
        client.get_file_systems.assert_not_called()

    def test_versions_read_fails_through_the_module_of_the_caller(self):
        """The module given to get_filesystem reports a failed versions read."""
        module = task_module(name="fs1", context=None)
        client = FakeClient(versions=PureError("Server is busy"))
        with pytest.raises(SystemExit):
            get_filesystem(module, client)
        assert failure(module) == VERSIONS_FAILED + "PureError: Server is busy"


class TestHumanToBytes:
    """Tests for human_to_bytes function."""

    def test_bytes(self):
        """Test byte conversion."""
        assert human_to_bytes("100B") == 100
        assert human_to_bytes("1024B") == 1024

    def test_kilobytes(self):
        """Test kilobyte conversion."""
        assert human_to_bytes("1K") == 1024
        assert human_to_bytes("10K") == 10240

    def test_megabytes(self):
        """Test megabyte conversion."""
        assert human_to_bytes("1M") == 1048576
        assert human_to_bytes("100M") == 104857600

    def test_gigabytes(self):
        """Test gigabyte conversion."""
        assert human_to_bytes("1G") == 1073741824
        assert human_to_bytes("100G") == 107374182400

    def test_terabytes(self):
        """Test terabyte conversion."""
        assert human_to_bytes("1T") == 1099511627776
        assert human_to_bytes("10T") == 10995116277760

    def test_petabytes(self):
        """Test petabyte conversion."""
        assert human_to_bytes("1P") == 1125899906842624

    def test_case_insensitive(self):
        """Test that units are case-insensitive."""
        assert human_to_bytes("1g") == 1073741824
        assert human_to_bytes("1G") == 1073741824


class TestHumanToReal:
    """Tests for human_to_real function."""

    def test_plain_number(self):
        """Test plain number without suffix."""
        assert human_to_real("1000") == "1000"
        assert human_to_real("5000") == "5000"

    def test_thousands(self):
        """Test K (thousands) suffix."""
        assert human_to_real("1K") == 1000
        assert human_to_real("10K") == 10000
        assert human_to_real("100K") == 100000

    def test_millions(self):
        """Test M (millions) suffix."""
        assert human_to_real("1M") == 1000000
        assert human_to_real("10M") == 10000000

    def test_case_insensitive(self):
        """Test that units are case-insensitive."""
        assert human_to_real("5k") == 5000
        assert human_to_real("5K") == 5000
        assert human_to_real("2m") == 2000000
        assert human_to_real("2M") == 2000000


class TestPollUntil:
    """Tests for poll_until."""

    @patch("plugins.module_utils.common.time")
    def test_finished_on_first_fetch_does_not_sleep(self, mock_time):
        """A result that is already final is returned without sleeping."""
        mock_time.monotonic.return_value = 100.0
        fetch = Mock(return_value="done")

        result, timed_out = poll_until(fetch, lambda item: item == "done", 60)

        assert result == "done"
        assert timed_out is False
        fetch.assert_called_once()
        mock_time.sleep.assert_not_called()

    @patch("plugins.module_utils.common.time")
    def test_polls_until_finished(self, mock_time):
        """Fetch is repeated with a sleep between polls until finished."""
        mock_time.monotonic.side_effect = [100.0, 100.0, 110.0, 120.0]
        fetch = Mock(side_effect=["running", "running", "passed"])

        result, timed_out = poll_until(fetch, lambda item: item == "passed", 60, 10)

        assert result == "passed"
        assert timed_out is False
        assert fetch.call_count == 3
        assert mock_time.sleep.call_args_list == [((10,),), ((10,),)]

    @patch("plugins.module_utils.common.time")
    def test_timeout_returns_last_result(self, mock_time):
        """When the deadline passes the last result is returned with timed_out."""
        mock_time.monotonic.side_effect = [100.0, 100.0, 125.0]
        fetch = Mock(return_value="running")

        result, timed_out = poll_until(fetch, lambda item: item == "passed", 20, 30)

        assert result == "running"
        assert timed_out is True
        assert fetch.call_count == 2
        # the single sleep was clamped to the time left, not the interval
        mock_time.sleep.assert_called_once_with(20)

    @patch("plugins.module_utils.common.time")
    def test_none_result_is_passed_to_finished(self, mock_time):
        """A fetch returning None is handed to finished, not treated as done."""
        mock_time.monotonic.side_effect = [100.0, 100.0, 200.0]
        fetch = Mock(return_value=None)

        result, timed_out = poll_until(fetch, lambda item: item is not None, 5)

        assert result is None
        assert timed_out is True


class TestWaitFor:
    """Tests for the wait_for polling helper."""

    @staticmethod
    def _module(check_mode=False):
        module = Mock()
        module.check_mode = check_mode
        module.fail_json = Mock(side_effect=SystemExit)
        return module

    @patch("plugins.module_utils.common.time")
    def test_returns_when_done_on_first_probe(self, mock_time):
        mock_time.monotonic.return_value = 0
        module = self._module()
        result = wait_for(module, lambda: "done", lambda v: v == "done", 60, "x")
        assert result == "done"
        mock_time.sleep.assert_not_called()
        module.fail_json.assert_not_called()

    @patch("plugins.module_utils.common.time")
    def test_polls_with_backoff_until_done(self, mock_time):
        mock_time.monotonic.side_effect = [0, 1, 2]
        module = self._module()
        probe = Mock(side_effect=["queued", "running", "completed"])
        result = wait_for(
            module, probe, lambda v: v == "completed", 600, "run 3 to complete"
        )
        assert result == "completed"
        assert probe.call_count == 3
        # 5 s then 7.5 s: interval backs off by half each time
        assert [c[0][0] for c in mock_time.sleep.call_args_list] == [5, 7.5]

    @patch("plugins.module_utils.common.time")
    def test_sleep_never_overshoots_deadline(self, mock_time):
        mock_time.monotonic.side_effect = [0, 58, 70]
        module = self._module()
        probe = Mock(side_effect=["running", "completed"])
        wait_for(module, probe, lambda v: v == "completed", 60, "x")
        assert mock_time.sleep.call_args_list[0][0][0] == 2

    @patch("plugins.module_utils.common.time")
    def test_fails_on_terminal_failure(self, mock_time):
        mock_time.monotonic.return_value = 0
        module = self._module()
        try:
            wait_for(
                module,
                lambda: "failed",
                lambda v: v == "completed",
                60,
                "run 3 to complete",
                is_failed=lambda v: "status failed" if v == "failed" else None,
            )
        except SystemExit:
            pass
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert msg == "Failed while waiting for run 3 to complete. Error: status failed"
        mock_time.sleep.assert_not_called()

    @patch("plugins.module_utils.common.time")
    def test_times_out_with_detail(self, mock_time):
        mock_time.monotonic.side_effect = [0, 100]
        module = self._module()
        try:
            wait_for(
                module,
                lambda: "running",
                lambda v: v == "completed",
                50,
                "run 3 to complete",
                detail="status {0}".format,
            )
        except SystemExit:
            pass
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert msg == (
            "Timed out after 50 seconds waiting for run 3 to complete. "
            "Last reported: status running"
        )
        mock_time.sleep.assert_not_called()

    @patch("plugins.module_utils.common.time")
    def test_times_out_without_detail(self, mock_time):
        mock_time.monotonic.side_effect = [0, 100]
        module = self._module()
        try:
            wait_for(module, lambda: None, lambda v: v is not None, 50, "x")
        except SystemExit:
            pass
        assert module.fail_json.call_args[1]["msg"] == (
            "Timed out after 50 seconds waiting for x."
        )

    @patch("plugins.module_utils.common.time")
    def test_skipped_in_check_mode(self, mock_time):
        module = self._module(check_mode=True)
        probe = Mock()
        assert wait_for(module, probe, lambda v: True, 60, "x") is None
        probe.assert_not_called()
        mock_time.monotonic.assert_not_called()

    @patch("plugins.module_utils.common.time")
    def test_polls_in_check_mode_when_asked(self, mock_time):
        mock_time.monotonic.return_value = 0
        module = self._module(check_mode=True)
        probe = Mock(return_value="done")
        result = wait_for(
            module, probe, lambda v: True, 60, "x", skip_in_check_mode=False
        )
        assert result == "done"
        probe.assert_called_once()
