"""
Unit tests for notes_service functions.

Tests cover service initialization and main functions using real components
where possible, with minimal mocking of external dependencies only.
"""

import pytest


class TestNotesService:
    """Test cases for notes_service functions."""

    @pytest.mark.asyncio
    async def test_service_imports_and_basic_structure(self) -> None:
        """Test that service modules can be imported and have expected structure."""
        # Test that we can import the main service functions
        from notes_service import initialize_notes_service, start_notes_service

        # Verify functions exist
        assert callable(initialize_notes_service)
        assert callable(start_notes_service)

    @pytest.mark.asyncio
    async def test_service_initialization_succeeds_with_redpanda(self) -> None:
        """Test that service initialization succeeds when Redpanda is available."""
        from notes_service import initialize_notes_service

        # This should succeed if Redpanda is available
        handler = await initialize_notes_service()

        # Verify we got a handler back
        assert handler is not None
        assert hasattr(handler, "consume_and_process_commands")
