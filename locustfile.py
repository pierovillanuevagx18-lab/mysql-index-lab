"""Load test for the report query. It uses whatever indexes the table has now.

locust --headless --users 20 --spawn-rate 20 --run-time 30s
"""

import random
import time

from locust import User, constant, task

from lab import QUERY, STORES, connect


class ReportUser(User):
    wait_time = constant(0)

    def on_start(self):
        self.connection = connect()

    def on_stop(self):
        self.connection.close()

    @task
    def daily_report(self):
        params = (random.randint(1, STORES), "2026-06-01", "2026-07-01")
        started = time.perf_counter()
        error = None
        try:
            with self.connection.cursor() as cursor:
                cursor.execute(QUERY, params)
                cursor.fetchall()
        except Exception as caught:
            error = caught
        self.environment.events.request.fire(
            request_type="SQL",
            name="daily report",
            response_time=(time.perf_counter() - started) * 1000,
            response_length=0,
            exception=error,
        )
