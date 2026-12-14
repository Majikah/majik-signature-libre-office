"""Tests for UNO frame initialization and window-peer handling."""

import types
import unittest

from majik_signature.uno_helpers import (
    frame_from_initialization_arguments,
    window_peer_from_frame,
)


class UnoFrameHelpersTests(unittest.TestCase):
    def test_extracts_frame_directly_from_protocol_handler_arguments(self):
        frame = types.SimpleNamespace(getContainerWindow=lambda: object())

        self.assertIs(frame_from_initialization_arguments((frame,)), frame)

    def test_extracts_legacy_named_frame_property(self):
        frame = types.SimpleNamespace(getContainerWindow=lambda: object())
        property_value = types.SimpleNamespace(Name="Frame", Value=frame)

        self.assertIs(frame_from_initialization_arguments((property_value,)), frame)

    def test_returns_none_when_no_frame_is_supplied(self):
        self.assertIsNone(frame_from_initialization_arguments(()))
        self.assertIsNone(frame_from_initialization_arguments((object(),)))

    def test_returns_window_peer_not_container_window(self):
        peer = object()
        container_window = types.SimpleNamespace(getPeer=lambda: peer)
        frame = types.SimpleNamespace(getContainerWindow=lambda: container_window)

        self.assertIs(window_peer_from_frame(frame), peer)

    def test_returns_none_when_frame_or_container_is_unavailable(self):
        self.assertIsNone(window_peer_from_frame(None))
        frame = types.SimpleNamespace(getContainerWindow=lambda: None)
        self.assertIsNone(window_peer_from_frame(frame))


if __name__ == "__main__":
    unittest.main()
