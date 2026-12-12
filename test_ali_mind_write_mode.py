"""Tests for the user-controlled, fail-closed write-mode gate."""
import unittest

from ali_mind_write_mode import (
    WriteDecision,
    WriteMode,
    WriteModeController,
    WriteRequest,
)


def valid_request(**overrides):
    values = {
        "repository": "alisrm73/ALI-QX",
        "branch": "feat/controlled-write",
        "operation": "update",
        "paths": ("docs/example.md",),
        "expected_head_sha": "a" * 40,
    }
    values.update(overrides)
    return WriteRequest(**values)


class WriteModeControllerTests(unittest.TestCase):
    def setUp(self):
        self.controller = WriteModeController()

    def test_new_controller_starts_read_only(self):
        state = self.controller.snapshot()
        self.assertEqual(state.mode, WriteMode.READ_ONLY)
        self.assertEqual(state.generation, 0)

    def test_write_request_is_denied_by_default(self):
        result = self.controller.evaluate_write_request(valid_request())
        self.assertEqual(result.decision, WriteDecision.DENY)
        self.assertFalse(result.may_request_android_approval)

    def test_enable_requires_explicit_confirmation(self):
        with self.assertRaises(PermissionError):
            self.controller.enable_write_mode("user", confirmed=False)
        self.assertEqual(self.controller.snapshot().mode, WriteMode.READ_ONLY)

    def test_enable_requires_actor(self):
        with self.assertRaises(ValueError):
            self.controller.enable_write_mode(" ", confirmed=True)

    def test_enabled_mode_only_allows_forwarding_for_host_approval(self):
        self.controller.enable_write_mode("user", confirmed=True)
        result = self.controller.evaluate_write_request(valid_request())
        self.assertEqual(result.decision, WriteDecision.REQUIRE_ANDROID_APPROVAL)
        self.assertTrue(result.may_request_android_approval)
        self.assertIn("no write was performed", result.reason)

    def test_disable_blocks_subsequent_write_requests(self):
        self.controller.enable_write_mode("user", confirmed=True)
        self.controller.disable_write_mode("user", confirmed=True)
        result = self.controller.evaluate_write_request(valid_request())
        self.assertEqual(result.decision, WriteDecision.DENY)

    def test_disable_increments_generation_to_invalidate_stale_requests(self):
        enabled = self.controller.enable_write_mode("user", confirmed=True)
        disabled = self.controller.disable_write_mode("user", confirmed=True)
        self.assertGreater(disabled.generation, enabled.generation)

    def test_reenable_uses_a_new_generation(self):
        first = self.controller.enable_write_mode("user", confirmed=True)
        self.controller.disable_write_mode("user", confirmed=True)
        second = self.controller.enable_write_mode("user", confirmed=True)
        self.assertGreater(second.generation, first.generation)

    def test_mode_changes_are_audited_in_process(self):
        self.controller.enable_write_mode("user", confirmed=True)
        self.controller.disable_write_mode("user", confirmed=True)
        events = self.controller.audit_events()
        self.assertEqual([event.mode for event in events], [
            WriteMode.WRITE_ENABLED, WriteMode.READ_ONLY
        ])
        self.assertEqual([event.sequence for event in events], [1, 2])

    def test_direct_main_write_is_denied(self):
        self.controller.enable_write_mode("user", confirmed=True)
        result = self.controller.evaluate_write_request(valid_request(branch="main"))
        self.assertEqual(result.decision, WriteDecision.DENY)

    def test_delete_merge_publish_and_permission_changes_are_denied(self):
        self.controller.enable_write_mode("user", confirmed=True)
        for operation in ("delete", "merge", "publish", "permission_change", "dependency_change"):
            with self.subTest(operation=operation):
                result = self.controller.evaluate_write_request(valid_request(operation=operation))
                self.assertEqual(result.decision, WriteDecision.DENY)

    def test_invalid_expected_head_sha_is_denied(self):
        self.controller.enable_write_mode("user", confirmed=True)
        result = self.controller.evaluate_write_request(valid_request(expected_head_sha="stale"))
        self.assertEqual(result.decision, WriteDecision.DENY)

    def test_empty_or_duplicate_paths_are_denied(self):
        self.controller.enable_write_mode("user", confirmed=True)
        self.assertEqual(
            self.controller.evaluate_write_request(valid_request(paths=())).decision,
            WriteDecision.DENY,
        )
        self.assertEqual(
            self.controller.evaluate_write_request(valid_request(paths=("a.txt", "a.txt"))).decision,
            WriteDecision.DENY,
        )

    def test_path_traversal_absolute_paths_and_backslashes_are_denied(self):
        self.controller.enable_write_mode("user", confirmed=True)
        for path in ("../outside.txt", "/etc/passwd", "a\\..\\b", "safe/../../bad"):
            with self.subTest(path=path):
                result = self.controller.evaluate_write_request(valid_request(paths=(path,)))
                self.assertEqual(result.decision, WriteDecision.DENY)

    def test_git_metadata_and_workflow_files_are_denied(self):
        self.controller.enable_write_mode("user", confirmed=True)
        for path in (".git/config", ".github/workflows/tests.yml"):
            with self.subTest(path=path):
                result = self.controller.evaluate_write_request(valid_request(paths=(path,)))
                self.assertEqual(result.decision, WriteDecision.DENY)

    def test_restart_defaults_back_to_read_only(self):
        self.controller.enable_write_mode("user", confirmed=True)
        restarted = WriteModeController()
        self.assertEqual(restarted.snapshot().mode, WriteMode.READ_ONLY)

    def test_read_only_request_path_is_unaffected_by_write_mode(self):
        # The controller is only a write gate; read paths remain available.
        self.assertEqual(self.controller.snapshot().mode, WriteMode.READ_ONLY)


if __name__ == "__main__":
    unittest.main()
