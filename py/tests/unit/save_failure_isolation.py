#!/usr/bin/env python3

# Copyright 2017-present, The Visdom Authors
# All rights reserved.
#
# This source code is licensed under the license found in the
# LICENSE file in the root directory of this source tree.

"""One environment that cannot be written must not stop the others saving.

``JSONStore.save_envs`` writes environments one after another, always in the
same order. An exception from one write used to leave the loop, so every
environment after it was skipped, on every autosave tick and again at shutdown.
These tests make one write fail and check that the rest still reach disk, that
the failure is logged, and that the failed environment stays unwritten so the
server keeps retrying it.
"""

import logging
import os

import pytest

from visdom.data_model.json_store import JSONStore
from visdom.server.app import Application

pytestmark = pytest.mark.unit

ENV = {"jsons": {}, "reload": {}}

# A null byte cannot be part of a path on any platform, so opening the file
# raises ValueError. This is the failure the issue says is reproducible
# everywhere.
NULL_EID = "bad\0env"


def _state(*eids):
    return {eid: dict(ENV) for eid in eids}


def _files(env_path):
    return sorted(f for f in os.listdir(env_path) if f.endswith(".json"))


def test_save_envs_skips_a_failing_env_and_writes_the_rest(env_path, caplog):
    store = JSONStore(env_path)

    with caplog.at_level(logging.ERROR):
        written = store.save_envs(
            _state("alpha", NULL_EID, "zeta"), ["alpha", NULL_EID, "zeta"]
        )

    assert written == ["alpha", "zeta"]
    assert _files(env_path) == ["alpha.json", "zeta.json"]
    assert "bad" in caplog.text


def test_save_envs_skips_an_oserror_and_writes_the_rest(env_path, monkeypatch):
    store = JSONStore(env_path)
    real_write = store._atomic_write

    def flaky_write(path, payload):
        if "beta" in path:
            raise OSError("The parameter is incorrect")
        real_write(path, payload)

    monkeypatch.setattr(store, "_atomic_write", flaky_write)

    written = store.save_envs(
        _state("alpha", "beta", "zeta"), ["alpha", "beta", "zeta"]
    )

    assert written == ["alpha", "zeta"]
    assert _files(env_path) == ["alpha.json", "zeta.json"]


def test_save_all_skips_a_failing_env_and_writes_the_rest(env_path):
    store = JSONStore(env_path)

    written = store.save_all(_state("alpha", NULL_EID, "zeta"))

    assert written == ["alpha", "zeta"]
    assert _files(env_path) == ["alpha.json", "zeta.json"]


def test_a_failing_env_is_left_out_of_the_written_ids(env_path):
    """``_settle_flush`` clears the dirty mark only for ids that were written."""
    store = JSONStore(env_path)

    written = store.save_envs(_state(NULL_EID), [NULL_EID])

    assert written == []


def test_shutdown_saves_every_env_after_a_failing_one(env_path):
    app = Application(port=8097, env_path=env_path)
    app.state.update(_state("alpha", NULL_EID, "zeta"))

    app.shutdown_storage()

    # A new Application always holds a "main" env, so compare with a subset.
    files = _files(env_path)
    assert {"alpha.json", "zeta.json"} <= set(files)
    assert not any("bad" in name for name in files)


def test_save_env_still_raises_for_a_single_failing_env(env_path):
    """The one-env API reports the failure to its caller instead of hiding it."""
    store = JSONStore(env_path)

    with pytest.raises(ValueError):
        store.save_env(NULL_EID, dict(ENV))
