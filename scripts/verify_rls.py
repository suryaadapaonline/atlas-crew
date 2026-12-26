"""Verify essential Supabase RLS behavior with two disposable test accounts.

This script is intentionally excluded from pytest and never prints credentials.
"""

from __future__ import annotations

import os
import sys
import uuid
from dataclasses import dataclass
from typing import Any

import httpx


@dataclass
class Account:
    user_id: str
    token: str


class RLSVerifier:
    def __init__(self) -> None:
        self.url = os.environ["SUPABASE_URL"].rstrip("/")
        self.key = os.environ["SUPABASE_ANON_KEY"]
        self.client = httpx.Client(timeout=12.0)
        self.results: list[tuple[str, bool]] = []

    def check(self, name: str, passed: bool) -> None:
        self.results.append((name, passed))
        print(f"{'PASS' if passed else 'FAIL'} {name}")

    def sign_in(self, suffix: str) -> Account:
        response = self.client.post(
            f"{self.url}/auth/v1/token?grant_type=password",
            headers={"apikey": self.key},
            json={
                "email": os.environ[f"TEST_USER_{suffix}_EMAIL"],
                "password": os.environ[f"TEST_USER_{suffix}_PASSWORD"],
            },
        )
        response.raise_for_status()
        data = response.json()
        return Account(user_id=data["user"]["id"], token=data["access_token"])

    def request(
        self,
        method: str,
        table: str,
        account: Account | None,
        *,
        params: dict[str, str] | None = None,
        body: Any = None,
        representation: bool = False,
    ) -> httpx.Response:
        headers = {"apikey": self.key}
        if account is not None:
            headers["Authorization"] = f"Bearer {account.token}"
        if representation:
            headers["Prefer"] = "return=representation"
        return self.client.request(
            method,
            f"{self.url}/rest/v1/{table}",
            params=params,
            json=body,
            headers=headers,
        )

    @staticmethod
    def new_trip(user_id: str, suffix: str) -> dict[str, Any]:
        return {
            "user_id": user_id,
            "title": f"RLS verification {suffix}",
            "origin": "Bengaluru",
            "destination": "Goa",
            "start_date": "2099-01-01",
            "end_date": "2099-01-03",
            "travelers": 1,
            "budget_minor": 100000,
            "currency": "INR",
            "status": "queued",
            "preferences": {},
        }

    def run(self) -> int:
        user_a = self.sign_in("A")
        user_b = self.sign_in("B")
        suffix = uuid.uuid4().hex[:10]

        a_create = self.request(
            "POST", "trips", user_a, body=self.new_trip(user_a.user_id, suffix), representation=True
        )
        a_created = a_create.is_success and bool(a_create.json())
        self.check("A inserts own trip", a_created)
        if not a_created:
            return 1
        trip_a = a_create.json()[0]["id"]

        read_a = self.request("GET", "trips", user_a, params={"id": f"eq.{trip_a}", "select": "id"})
        self.check("A reads own trip", read_a.is_success and len(read_a.json()) == 1)
        update_a = self.request(
            "PATCH", "trips", user_a,
            params={"id": f"eq.{trip_a}"}, body={"title": f"Updated {suffix}"},
        )
        verify_update = self.request("GET", "trips", user_a, params={"id": f"eq.{trip_a}", "select": "title"})
        self.check(
            "A updates own trip",
            update_a.is_success and verify_update.is_success and verify_update.json()[0]["title"] == f"Updated {suffix}",
        )

        b_create = self.request(
            "POST", "trips", user_b, body=self.new_trip(user_b.user_id, suffix), representation=True
        )
        b_created = b_create.is_success and bool(b_create.json())
        self.check("B inserts own trip", b_created)
        if not b_created:
            return 1
        trip_b = b_create.json()[0]["id"]

        b_read_a = self.request("GET", "trips", user_b, params={"id": f"eq.{trip_a}", "select": "id"})
        self.check("B cannot read A trip", b_read_a.is_success and b_read_a.json() == [])
        b_update_a = self.request("PATCH", "trips", user_b, params={"id": f"eq.{trip_a}"}, body={"title": "tampered"})
        b_delete_a = self.request("DELETE", "trips", user_b, params={"id": f"eq.{trip_a}"})
        still_a = self.request("GET", "trips", user_a, params={"id": f"eq.{trip_a}", "select": "title"})
        self.check(
            "B cannot update or delete A trip",
            b_update_a.is_success and b_delete_a.is_success and still_a.is_success
            and still_a.json() and still_a.json()[0]["title"] == f"Updated {suffix}",
        )

        anon_responses = [
            self.request("GET", table, None, params={"select": "id"})
            for table in ("trips", "itinerary_items", "agent_logs")
        ]
        self.check(
            "anon cannot read any protected table",
            all(not response.is_success or response.json() == [] for response in anon_responses),
        )
        foreign_trip = self.request(
            "POST", "trips", user_b, body=self.new_trip(user_a.user_id, "foreign"),
        )
        self.check("B cannot insert a trip with A user_id", not foreign_trip.is_success)

        own_log = self.request(
            "POST", "agent_logs", user_a,
            body={"trip_id": trip_a, "user_id": user_a.user_id, "seq": 1,
                  "agent": "system", "event_type": "run_started", "payload": {"message": "test"}},
            representation=True,
        )
        self.check("A inserts own agent log", own_log.is_success)
        if own_log.is_success and own_log.json():
            log_id = own_log.json()[0]["id"]
            log_update = self.request(
                "PATCH", "agent_logs", user_a, params={"id": f"eq.{log_id}"}, body={"event_type": "done"}
            )
            log_delete = self.request("DELETE", "agent_logs", user_a, params={"trip_id": f"eq.{trip_a}"})
            log_read = self.request("GET", "agent_logs", user_a, params={"trip_id": f"eq.{trip_a}", "select": "seq"})
            self.check(
                "agent_logs cannot be updated or deleted",
                not log_update.is_success and not log_delete.is_success
                and log_read.is_success and len(log_read.json()) == 1,
            )
        b_log = self.request(
            "POST", "agent_logs", user_b,
            body={"trip_id": trip_b, "user_id": user_b.user_id, "seq": 1,
                  "agent": "system", "event_type": "run_started", "payload": {}},
            representation=True,
        )
        if b_log.is_success and b_log.json():
            b_log_id = b_log.json()[0]["id"]
            b_log_update = self.request(
                "PATCH", "agent_logs", user_b,
                params={"id": f"eq.{b_log_id}"}, body={"event_type": "done"},
            )
            b_log_delete = self.request("DELETE", "agent_logs", user_b, params={"id": f"eq.{b_log_id}"})
            self.check(
                "other owner also cannot update or delete agent logs",
                not b_log_update.is_success and not b_log_delete.is_success,
            )
        else:
            self.check("other owner also cannot update or delete agent logs", False)

        cross_item = self.request(
            "POST", "itinerary_items", user_b,
            body={"trip_id": trip_a, "user_id": user_b.user_id, "day_index": 1,
                  "position": 1, "kind": "activity", "title": "Cross-user", "details": {}},
        )
        self.check("B cannot attach an itinerary item to A trip", not cross_item.is_success)
        cross_log = self.request(
            "POST", "agent_logs", user_b,
            body={"trip_id": trip_a, "user_id": user_b.user_id, "seq": 99,
                  "agent": "system", "event_type": "run_started", "payload": {}},
        )
        self.check("B cannot attach an agent log to A trip", not cross_log.is_success)

        delete_a = self.request("DELETE", "trips", user_a, params={"id": f"eq.{trip_a}"})
        delete_b = self.request("DELETE", "trips", user_b, params={"id": f"eq.{trip_b}"})
        verify_delete = self.request("GET", "trips", user_a, params={"id": f"eq.{trip_a}", "select": "id"})
        self.check(
            "A can delete own trip",
            delete_a.is_success and delete_b.is_success and verify_delete.is_success and verify_delete.json() == [],
        )
        failures = sum(not passed for _, passed in self.results)
        print(f"{len(self.results) - failures} passed, {failures} failed")
        return 1 if failures else 0


def main() -> int:
    required = (
        "SUPABASE_URL", "SUPABASE_ANON_KEY", "TEST_USER_A_EMAIL", "TEST_USER_A_PASSWORD",
        "TEST_USER_B_EMAIL", "TEST_USER_B_PASSWORD",
    )
    missing = [name for name in required if not os.environ.get(name)]
    if missing:
        print(f"FAIL missing environment variables: {', '.join(missing)}")
        return 2
    try:
        return RLSVerifier().run()
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        # Do not print response bodies; they can include sensitive auth details.
        print(f"FAIL RLS verification setup or request failed ({type(exc).__name__})")
        return 1


if __name__ == "__main__":
    sys.exit(main())
