"""A disabled publish switch must be loud, never a silent no-op."""

import logging
from unittest.mock import patch

from django.test import override_settings

from apps.publisher.engine import PublishEngine


@override_settings(AVIA_PUBLISH_ENABLED=False)
def test_disabled_switch_logs_error_when_posts_are_due(caplog):
    engine = PublishEngine()
    with (
        patch.object(engine, "_count_due_while_disabled", return_value=2),
        caplog.at_level(logging.ERROR, logger="apps.publisher.engine"),
    ):
        assert engine.poll_and_publish() == 0
    assert "AVIA_PUBLISH_ENABLED=false" in caplog.text
    assert "2 post(s)" in caplog.text


@override_settings(AVIA_PUBLISH_ENABLED=False)
def test_disabled_switch_is_quiet_with_nothing_due(caplog):
    engine = PublishEngine()
    with (
        patch.object(engine, "_count_due_while_disabled", return_value=0),
        caplog.at_level(logging.ERROR, logger="apps.publisher.engine"),
    ):
        assert engine.poll_and_publish() == 0
    assert caplog.text == ""
