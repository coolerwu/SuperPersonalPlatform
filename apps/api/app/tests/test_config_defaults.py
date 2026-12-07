"""Default-value contracts for RuntimeSettings.

Read the field defaults instead of instantiating Settings with no env, so a
developer's local ``.env`` cannot change what this test asserts.
"""

from app.config import Settings


def test_inbound_batching_defaults():
    fields = Settings.model_fields
    assert fields["channel_inbound_batch_seconds"].default == 6.0
    assert fields["channel_inbound_batch_max_seconds"].default is None


def test_retention_defaults_to_keep():
    from app.services.settings_store import RuntimeSection

    assert Settings.model_fields["session_retention_days"].default == 0
    assert RuntimeSection.model_fields["session_retention_days"].default == 0
