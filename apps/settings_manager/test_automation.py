import pytest

from apps.settings_manager import automation
from apps.settings_manager.models import WorkspaceSetting


@pytest.fixture
def ws(db, organization):
    from apps.workspaces.models import Workspace

    return Workspace.objects.create(name="Cfg WS", organization=organization)


def test_defaults_come_from_app_defaults(ws):
    assert automation.ws(ws.id, "broadcast.stagger_minutes") == 10
    assert automation.ws(ws.id, "autoreply.enabled") is True
    assert automation.ws(ws.id, "stories.times") == "09:30, 13:30, 19:30"


def test_save_overrides_and_coerces(ws):
    form = {k: ("1" if automation.KINDS[k] is int else "") for k in automation.KINDS}
    form.update({"broadcast.stagger_minutes": "25", "broadcast.caption_suffix": " #avia ", "stories.times": "08:00"})
    assert automation.save(ws, form) == []
    assert automation.ws(ws.id, "broadcast.stagger_minutes") == 25
    assert automation.ws(ws.id, "broadcast.caption_suffix") == "#avia"
    # unchecked checkboxes are stored as False
    assert automation.ws(ws.id, "autoreply.enabled") is False


def test_bad_number_saves_nothing(ws):
    form = {k: "1" for k in automation.KINDS if automation.KINDS[k] is int}
    form["broadcast.stagger_minutes"] = "abc"
    errors = automation.save(ws, form)
    assert errors and not WorkspaceSetting.objects.filter(workspace=ws).exists()


def test_corrupt_stored_value_falls_back(ws):
    WorkspaceSetting.objects.create(workspace=ws, key="stories.max_batch", value="no")
    assert automation.ws(ws.id, "stories.max_batch") == 60
