"""Restart must adopt a completed fresh checkpoint before stopping Toast."""
import os
import threading
import time
from unittest.mock import Mock

import pytest

from moo_conformance.runner import YamlTestRunner
from moo_conformance.schema import validate_test_suite
from moo_conformance.server import ManagedServer, checkpoint_log_pending, snapshot_regular_files


def test_restart_waits_for_publication_and_ignores_stale_or_partial_output(tmp_path, monkeypatch):
    database = tmp_path / 'Test.db'
    database.write_text('old input')
    stale = tmp_path / 'Test.db.out'
    stale.write_text('stale checkpoint')
    os.utime(stale, (4000000000, 4000000000))  # Newest timestamp must not trump freshness.
    boundary = snapshot_regular_files(tmp_path)
    partial = tmp_path / 'Test.db.new.#1#'
    partial.write_text('fresh checkpoint')
    server = ManagedServer('fake {db} {port}', database)
    server._db_copy_path = database
    server._temp_dir = str(tmp_path)
    events = []
    server.stop = lambda **kwargs: events.append(('stop', database.read_text()))
    server.start = lambda **kwargs: events.append(('start', database.read_text()))

    def publish(seconds):
        assert events == []  # Neither stop nor stale adoption may precede publication.
        assert database.read_text() == 'old input'
        partial.rename(tmp_path / 'Test.db.new')

    monkeypatch.setattr('moo_conformance.server.time.sleep', publish)
    server.restart(checkpoint_timeout_ms=1000, checkpoint_boundary=boundary)
    assert events == [('stop', 'fresh checkpoint'), ('start', 'fresh checkpoint')]


def test_checkpoint_timeout_preserves_live_server_and_old_input(tmp_path):
    database = tmp_path / 'Test.db'
    database.write_text('old input')
    (tmp_path / 'Test.db.new').write_text('stale checkpoint')
    boundary = snapshot_regular_files(tmp_path)
    server = ManagedServer('fake {db} {port}', database)
    server._db_copy_path = database
    server._temp_dir = str(tmp_path)
    server.stop = Mock()
    server.start = Mock()
    with pytest.raises(TimeoutError, match='fresh completed checkpoint'):
        server.restart(checkpoint_timeout_ms=0, checkpoint_boundary=boundary)
    server.stop.assert_not_called()
    server.start.assert_not_called()
    assert database.read_text() == 'old input'


def test_yaml_checkpoint_deadline_reaches_restart_with_test_boundary(tmp_path):
    suite = validate_test_suite({'name': 'checkpoint', 'tests': [{
        'name': 'wait', 'steps': [{'restart_server': {'checkpoint_timeout_ms': 5000}}],
    }]})
    transport = Mock()
    transport.current_user = 'wizard'
    server = Mock()
    server.host = 'localhost'
    server.port = 12345
    server.process_file_snapshot = {}
    runner = YamlTestRunner(transport, managed_server=server)
    boundary = {'Test.db.new': (1, 2, 3, 4, 5)}
    runner._file_boundary = boundary
    runner._execute_steps(suite.tests[0])
    server.restart.assert_called_once_with(
        db_path=None, down_ms=0, checkpoint_timeout_ms=5000, checkpoint_boundary=boundary,
        ignore_sighup=False, arguments=None)


@pytest.mark.parametrize('deadline', [-1, True, '5000', 1.5, None])
def test_checkpoint_deadline_rejects_invalid_values(deadline):
    with pytest.raises(ValueError, match='checkpoint_timeout_ms'):
        validate_test_suite({'name': 'checkpoint', 'tests': [{
            'name': 'invalid', 'steps': [{'restart_server': {'checkpoint_timeout_ms': deadline}}],
        }]})


def test_restart_ignores_checkpoint_an_earlier_test_requested(tmp_path, monkeypatch):
    """A checkpoint an earlier test requested is not the restarting test's checkpoint.

    The earlier request is logged but its checkpoint starts and publishes a full
    second later, longer than any quiet period, as a slow checkpoint does.
    """
    database = tmp_path / 'Test.db'
    database.write_text('old input')
    log_path = tmp_path / 'server.log'
    log_path.write_text('level=INFO msg="CHECKPOINTING: dump_database() requested"\n')
    server = ManagedServer('fake {db} {port}', database)
    server._db_copy_path = database
    server._temp_dir = str(tmp_path)
    server._log_path = str(log_path)
    server._process_log_offset = 0
    server._port = 12345
    server.stop = Mock()
    server.start = Mock()
    transport = Mock()
    transport.current_user = 'wizard'
    runner = YamlTestRunner(transport, managed_server=server, server_dir=str(tmp_path))
    runner._process_log_boundary_pending = False
    suite = validate_test_suite({'name': 'checkpoint', 'tests': [{
        'name': 'restart', 'steps': [{'restart_server': {'checkpoint_timeout_ms': 1000}}],
    }]})

    def log(line):
        with log_path.open('a') as handle:
            handle.write(line + '\n')

    def earlier_checkpoint():
        log('level=INFO msg="checkpoint started"')
        (tmp_path / 'Test.db.tmp').write_text('earlier test state')
        os.replace(tmp_path / 'Test.db.tmp', tmp_path / 'Test.db.new')
        log('level=INFO msg="checkpoint complete" duration_ms=1000')

    earlier = threading.Timer(1.0, earlier_checkpoint)
    real_sleep = time.sleep

    def restart(**kwargs):
        earlier.join()

        def publish_own(seconds):
            # This test's dump publishes only after the restart starts polling.
            own = tmp_path / 'Test.db.tmp'
            own.write_text('this test state')
            os.replace(own, tmp_path / 'Test.db.new')
            real_sleep(seconds)

        monkeypatch.setattr('moo_conformance.server.time.sleep', publish_own)
        ManagedServer.restart(server, **kwargs)
        monkeypatch.setattr('moo_conformance.server.time.sleep', real_sleep)

    server.restart = restart
    monkeypatch.setattr(ManagedServer, 'process_file_snapshot', {}, raising=False)
    earlier.start()
    runner.run_test(suite.tests[0])
    assert database.read_text() == 'this test state'


@pytest.mark.parametrize(('log', 'pending'), [
    ('', None),
    ('msg="CHECKPOINTING: dump_database() requested"', 'a checkpoint request has not started'),
    ('msg="CHECKPOINTING: dump_database() requested"\nmsg="checkpoint started"',
     '1 checkpoint(s) started and not finished'),
    ('msg="CHECKPOINTING: dump_database() requested"\nmsg="checkpoint started"\n'
     'msg="CHECKPOINTING: dump_database() requested"\nmsg="checkpoint complete"',
     'a checkpoint request has not started'),
    ('msg="checkpoint started"\nlevel=ERROR msg="checkpoint failed"', None),
    ('Dec  3 18:00:00: CHECKPOINTING on Test.db.new.#1# ...',
     '1 checkpoint(s) started and not finished'),
    ('Dec  3 18:00:00: CHECKPOINTING on Test.db.new.#1# ...\n'
     'Dec  3 18:00:01: CHECKPOINTING on Test.db.new.#1# finished',
     'Test.db.new.#1# is not yet renamed'),
    ('Dec  3 18:00:00: CHECKPOINTING due to remote request signal.',
     'a checkpoint request has not started'),
    ('Dec  3 18:00:00: CHECKPOINTING on Test.db.new.#1# ...\n'
     'Dec  3 18:00:01: Abandoning checkpoint attempt ...', None),
])
def test_checkpoint_log_pending(tmp_path, log, pending):
    if 'not yet renamed' in (pending or ''):
        (tmp_path / 'Test.db.new.#1#').write_text('temporary')
    assert checkpoint_log_pending(log, tmp_path) == pending
