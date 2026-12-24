"""A suite's teardown runs once, after its last test, as the user it names."""

from types import SimpleNamespace
from unittest.mock import Mock, call

from moo_conformance import plugin
from moo_conformance.runner import YamlTestRunner
from moo_conformance.schema import MooTestCase, MooTestSuite, SetupTeardown


def _item(suite: MooTestSuite, runner: YamlTestRunner) -> SimpleNamespace:
    return SimpleNamespace(
        callspec=SimpleNamespace(params={"yaml_test_case": (suite, MooTestCase(name="t"))}),
        funcargs={"runner": runner},
    )


def _suite(name: str = "limits") -> MooTestSuite:
    return MooTestSuite(
        name=name,
        setup=SetupTeardown(permission="wizard", code="set_up();"),
        teardown=SetupTeardown(permission="wizard", code="tear_down();"),
    )


def test_teardown_runs_only_after_the_last_test_of_a_suite():
    transport = Mock()
    runner = YamlTestRunner(transport)
    first, second = _suite("first"), _suite("second")
    runner.run_suite_setup(first)
    transport.reset_mock()

    plugin.pytest_runtest_teardown(_item(first, runner), _item(first, runner))
    transport.execute.assert_not_called()

    plugin.pytest_runtest_teardown(_item(first, runner), _item(second, runner))
    transport.execute.assert_called_once_with("tear_down();")

    runner.run_suite_setup(second)
    transport.reset_mock()
    plugin.pytest_runtest_teardown(_item(second, runner), None)
    transport.execute.assert_called_once_with("tear_down();")


def test_a_suite_whose_tests_were_all_skipped_has_no_teardown():
    transport = Mock()
    runner = YamlTestRunner(transport)

    plugin.pytest_runtest_teardown(_item(_suite(), runner), None)

    assert transport.mock_calls == []


def test_teardown_runs_as_its_own_user_and_lets_setup_run_again():
    transport = Mock()
    runner = YamlTestRunner(transport)
    suite = _suite()

    runner.run_suite_setup(suite)
    transport.reset_mock()
    runner.run_suite_teardown(suite)

    assert transport.mock_calls == [call.switch_user("wizard"), call.execute("tear_down();")]

    transport.reset_mock()
    runner.run_suite_setup(suite)
    transport.execute.assert_called_once_with("set_up();")


def test_teardown_is_skipped_when_setup_never_ran():
    transport = Mock()

    YamlTestRunner(transport).run_suite_teardown(_suite())

    assert transport.mock_calls == []
