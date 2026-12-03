"""Run the Fantasy Hockey GM offline regression suite."""

import socket
import sys
import unittest

from unittest.mock import patch


TEST_MODULES = (
    'test_optimizers',
    'test_refresh_safety',
    'test_refresh_pipeline',
    'test_collection_validator',
    'test_trade_intelligence',
    'test_sustainable_valuation',
    'test_sustainable_trade_impact',
    'test_historical_intelligence',
    'test_trade_refresh',
    'test_sustainable_waivers',
    'test_position_coverage',
    'test_waiver_watchlist',
    'test_waiver_refresh',
    'test_ir_capacity',
    'test_cache_efficiency',
    'test_ir_intelligence',
    'test_ir_refresh',
    'test_goalie_workload',
    'test_goalie_championship',
    'test_goalie_forecast_delta',
    'test_goalie_stress',
    'test_goalie_recovery',
    'test_goalie_refresh',
    'test_gm_action_center',
    'test_gm_action_loader',
    'test_gm_action_safety',
    'test_gm_daily_goalies',
    'test_api_monitor',
    'test_nhl_identity_cache',
    'test_api_async_monitor',
    'test_nhl_schedule_cache',
    'test_refresh_context',
    'test_schedule_integration',
    'test_api_budget',
    'test_api_protection',
    'test_api_retry_policy',
    'test_refresh_cooldown',
    'test_refresh_cooldown_integration',
    "test_gm_runner",
    "test_gm_run_health",
    "test_api_emergency_guard",
    "test_gm_interruptions",
    "test_refresh_recovery_guard",
    "test_refresh_recovery_integration",
    "test_refresh_subprocess",
    "test_goalie_refresh_policy",
    "test_goalie_refresh_history",
    "test_gm_pregame",
    "test_goalie_game_identity",
    "test_gm_pregame_execution",
    "test_goalie_cross_date",
    "test_gm_pregame_authorization",
    "test_refresh_callbacks",
    "test_daily_standings",
    "test_gm_pushbullet",
)


def main():
    import os
    os.environ["PUSHBULLET_ACCESS_TOKEN"] = ""
    blocked_attempts = []

    def block_network(*args, **kwargs):
        blocked_attempts.append("Network operation")
        raise RuntimeError(
            "Network access is prohibited "
            "during offline regression tests."
        )

    print("=" * 70)
    print("FANTASY HOCKEY GM - OFFLINE REGRESSION SUITE")
    print("=" * 70)

    print("Approved test modules:", len(TEST_MODULES))
    print("Python socket network guard: ENABLED")
    print(flush=True)

    with (
        patch.object(
            socket.socket,
            "connect",
            block_network,
        ),
        patch.object(
            socket.socket,
            "connect_ex",
            block_network,
        ),
        patch.object(
            socket,
            "create_connection",
            block_network,
        ),
        patch.object(
            socket,
            "getaddrinfo",
            block_network,
        ),
        patch.object(
            socket.socket,
            "sendto",
            block_network,
        ),
    ):
        loader = unittest.TestLoader()

        suite = loader.loadTestsFromNames(
            TEST_MODULES
        )

        result = unittest.TextTestRunner(
            verbosity=2
        ).run(suite)

    print("\n" + "=" * 70)
    print("OFFLINE REGRESSION SUMMARY")
    print("=" * 70)

    print("Tests run:", result.testsRun)
    print("Failures:", len(result.failures))
    print("Errors:", len(result.errors))
    print("Skipped:", len(result.skipped))
    print("Blocked network attempts:", len(blocked_attempts))

    passed = (
        result.wasSuccessful()
        and result.testsRun > 0
        and not blocked_attempts
    )

    print("Status:", "PASSED" if passed else "FAILED")

    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
