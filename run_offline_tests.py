"""Run the Fantasy Hockey GM offline regression suite."""

import socket
import sys
import unittest

from unittest.mock import patch


TEST_MODULES = (
    'tests.test_optimizers',
    'tests.test_refresh_safety',
    'tests.test_refresh_pipeline',
    'tests.test_collection_validator',
    'tests.test_trade_intelligence',
    'tests.test_sustainable_valuation',
    'tests.test_sustainable_trade_impact',
    'tests.test_historical_intelligence',
    'tests.test_trade_refresh',
    'tests.test_sustainable_waivers',
    'tests.test_position_coverage',
    'tests.test_waiver_watchlist',
    'tests.test_waiver_refresh',
    'tests.test_ir_capacity',
    'tests.test_cache_efficiency',
    'tests.test_ir_intelligence',
    'tests.test_ir_refresh',
    'tests.test_goalie_workload',
    'tests.test_goalie_championship',
    'tests.test_goalie_forecast_delta',
    'tests.test_goalie_stress',
    'tests.test_goalie_recovery',
    'tests.test_goalie_refresh',
    'tests.test_gm_action_center',
    'tests.test_gm_action_loader',
    'tests.test_gm_action_safety',
    'tests.test_gm_daily_goalies',
    'tests.test_api_monitor',
    'tests.test_nhl_identity_cache',
    'tests.test_api_async_monitor',
    'tests.test_nhl_schedule_cache',
    'tests.test_refresh_context',
    'tests.test_schedule_integration',
    'tests.test_api_budget',
    'tests.test_api_protection',
    'tests.test_api_retry_policy',
    'tests.test_refresh_cooldown',
    'tests.test_refresh_cooldown_integration',
    "tests.test_gm_runner",
    "tests.test_gm_run_health",
    "tests.test_api_emergency_guard",
    "tests.test_gm_interruptions",
    "tests.test_refresh_recovery_guard",
    "tests.test_refresh_recovery_integration",
    "tests.test_refresh_subprocess",
    "tests.test_goalie_refresh_policy",
    "tests.test_goalie_refresh_history",
    "tests.test_gm_pregame",
    "tests.test_goalie_game_identity",
    "tests.test_gm_pregame_execution",
    "tests.test_goalie_cross_date",
    "tests.test_gm_pregame_authorization",
    "tests.test_refresh_callbacks",
    "tests.test_daily_standings",
    "tests.test_gm_pushbullet",
    "tests.test_ownership_refresh",
    "tests.test_games_usage_sync",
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
