"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""

import pickle
from types import SimpleNamespace

import pytest

from openpilot.common.hardware import hw
from openpilot.common.test import OpenpilotTestCase
import openpilot.sunnypilot.modeld_v2.modeld as modeld_module
from openpilot.sunnypilot.modeld_v2.tests import helpers as tests_helpers
from openpilot.sunnypilot.modeld_v2.tests.helpers import DummyModel, DummyBundle, CAM_W, CAM_H

tmp_path = tests_helpers.tmp_path


class TestFallback(OpenpilotTestCase):
  def test_find_dual_model_in_bundle(self, tmp_path, monkeypatch):
    lebowski_file = 'driving_lebowski.pkl'
    tsfdo_file = 'driving_tsfdo.pkl'
    (tmp_path / lebowski_file).write_bytes(b'fkasdjfkljf')
    (tmp_path / tsfdo_file).write_bytes(b'dskfajklsdjlsfka')

    monkeypatch.setattr(hw.Paths, 'model_root', staticmethod(lambda: str(tmp_path)))
    big_bundle = DummyBundle(models=[DummyModel('supercombo', lebowski_file)])
    small_bundle = DummyBundle(models=[DummyModel('supercombo', tsfdo_file)])
    big_pkl = modeld_module._find_driving_pkl(big_bundle)
    small_pkl = modeld_module._find_driving_pkl(small_bundle)

    assert big_pkl is not None and lebowski_file in big_pkl
    assert small_pkl is not None and tsfdo_file in small_pkl

  def test_local_models_and_init_modelstate_fallback(self, tmp_path, monkeypatch):
    monkeypatch.setattr(hw.Paths, 'model_root', staticmethod(lambda: str(tmp_path)))
    # Loader behavior must not depend on whichever model a live catalog lists
    # last today. Keep both artifacts local.
    big_bundle = DummyBundle(models=[DummyModel('supercombo', 'driving_test_big_tinygrad.pkl')])
    small_bundle = DummyBundle(models=[DummyModel('supercombo', 'driving_test_small_tinygrad.pkl')])

    oob_bytes = pickle.dumps(tests_helpers.make_pkl_data(tests_helpers.ARCHETYPES['supercombo_non20hz']))
    monkeypatch.setattr(modeld_module, 'load_model', lambda path, **_: pickle.loads(open(path, 'rb').read()))

    for bundle in (big_bundle, small_bundle):
      (tmp_path / bundle.models[0].artifact.fileName).write_bytes(oob_bytes)

    monkeypatch.setattr(modeld_module, 'get_active_bundle', lambda params=None, *, chestnut=None: small_bundle)
    assert modeld_module.ModelState(CAM_W, CAM_H, chestnut=False).chestnut is False

    monkeypatch.setattr(modeld_module, 'get_active_bundle', lambda params=None, *, chestnut=None: big_bundle)
    try:
      assert modeld_module.ModelState(CAM_W, CAM_H, chestnut=True).chestnut is True
    except Exception as e:
      assert "AMD" in str(e) or "device" in str(e).lower()

  def _small_load(self, monkeypatch, *, backup_generation=12, backup=True):
    """Runs load_small_model with a slot model that does not load; returns the bundles tried."""
    active = SimpleNamespace(ref="active", displayName="Active", generation=12, is20hz=True)
    earlier = SimpleNamespace(ref="earlier", displayName="Earlier", generation=backup_generation, is20hz=True)
    tried = []
    def model_state(cam_w, cam_h, chestnut, bundle=None):
      tried.append(bundle)
      if bundle is None:
        raise RuntimeError("does not load")
      return bundle
    def fallback(source, *, exclude_ref):
      assert (source, exclude_ref) == ("qcom", "active")
      return {"ref": "earlier"} if backup else None
    monkeypatch.setattr(modeld_module, "ModelState", model_state)
    monkeypatch.setattr(modeld_module, "get_active_bundle", lambda params=None, *, chestnut=None: active)
    monkeypatch.setattr(modeld_module, "runnable_fallback", fallback)
    monkeypatch.setattr(modeld_module, "_parse_active_bundle", lambda raw: earlier if raw else None)
    return earlier, tried

  def test_a_small_model_that_does_not_load_gives_way_to_the_earlier_one(self, monkeypatch):
    for big_in_charge, generation in ((True, 12), (True, 9), (False, 12)):
      earlier, tried = self._small_load(monkeypatch, backup_generation=generation)
      assert modeld_module.load_small_model(CAM_W, CAM_H, big_in_charge) is earlier
      assert tried == [None, earlier]

  def test_the_load_error_stands_without_a_usable_earlier_one(self, monkeypatch):
    # the rest of the stack goes by the slot's bundle, so alone in charge it has to be of the same kind
    for big_in_charge, kwargs in ((True, {"backup": False}), (False, {"backup_generation": 9})):
      _, tried = self._small_load(monkeypatch, **kwargs)
      with pytest.raises(RuntimeError, match="does not load"):
        modeld_module.load_small_model(CAM_W, CAM_H, big_in_charge)
      assert tried == [None]
