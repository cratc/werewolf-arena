import sqlite3
from datetime import UTC, datetime

from app.ai import AIConfig
from app.ai.profiles import BindingUpdate, ModelProfile, ProfileUpdate, SeatBinding
from app.db import SQLiteStore


class ProfileStore(SQLiteStore):
    def import_default(self, config: AIConfig) -> None:
        if not config.base_url.strip() or not config.model.strip():
            return
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            if connection.execute("SELECT 1 FROM model_profiles LIMIT 1").fetchone():
                return
            profile = ModelProfile(
                id="default", name="default", base_url=config.base_url,
                api_key=config.key, model=config.model,
            )
            self._insert(connection, profile)

    def _insert(self, connection: sqlite3.Connection, profile: ModelProfile) -> bool:
        values = profile.model_dump()
        values["api_key"] = profile.api_key.get_secret_value()
        values["now"] = datetime.now(UTC).isoformat()
        cursor = connection.execute(
            """INSERT INTO model_profiles
               (id, name, base_url, api_key, model, temperature, max_tokens, timeout_seconds,
                created_at, updated_at)
               VALUES (:id, :name, :base_url, :api_key, :model, :temperature, :max_tokens,
                       :timeout_seconds, :now, :now)
               ON CONFLICT(id) DO NOTHING""",
            values,
        )
        return cursor.rowcount == 1

    def create_profile(self, profile: ModelProfile) -> bool:
        with self._connect() as connection:
            return self._insert(connection, profile)

    def list_profiles(self) -> list[ModelProfile]:
        with self._connect() as connection:
            rows = connection.execute("SELECT * FROM model_profiles ORDER BY created_at, id")
            return [ModelProfile(**dict(row)) for row in rows]

    def get_profile(self, profile_id: str) -> ModelProfile | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM model_profiles WHERE id = ?", (profile_id,)
            ).fetchone()
        return ModelProfile(**dict(row)) if row else None

    def update_profile(self, profile_id: str, changes: ProfileUpdate) -> ModelProfile | None:
        values = changes.model_dump()
        values["id"] = profile_id
        values["api_key"] = changes.replacement_key()
        values["now"] = datetime.now(UTC).isoformat()
        with self._connect() as connection:
            row = connection.execute(
                """UPDATE model_profiles SET
                       name = coalesce(:name, name), base_url = coalesce(:base_url, base_url),
                       api_key = coalesce(:api_key, api_key), model = coalesce(:model, model),
                       temperature = coalesce(:temperature, temperature),
                       max_tokens = coalesce(:max_tokens, max_tokens),
                       timeout_seconds = coalesce(:timeout_seconds, timeout_seconds), updated_at = :now
                   WHERE id = :id RETURNING *""",
                values,
            ).fetchone()
        return ModelProfile(**dict(row)) if row else None

    def delete_profile(self, profile_id: str) -> bool:
        with self._connect() as connection:
            cursor = connection.execute("DELETE FROM model_profiles WHERE id = ?", (profile_id,))
            return cursor.rowcount == 1

    def list_bindings(self) -> list[SeatBinding]:
        with self._connect() as connection:
            rows = connection.execute("SELECT * FROM seat_bindings ORDER BY seat")
            return [SeatBinding(**dict(row)) for row in rows]

    def bound_profiles(self, seats: int) -> dict[int, ModelProfile]:
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT b.seat, p.* FROM seat_bindings b
                   JOIN model_profiles p ON p.id = b.profile_id WHERE b.seat <= ?""",
                (seats,),
            )
            return {row["seat"]: ModelProfile(**dict(row)) for row in rows}

    def set_binding(self, seat: int, changes: BindingUpdate) -> SeatBinding | None:
        with self._connect() as connection:
            row = connection.execute(
                """UPDATE seat_bindings SET profile_id = :profile_id,
                       persona = CASE WHEN :set_persona THEN :persona ELSE persona END
                   WHERE seat = :seat AND
                       (:profile_id IS NULL OR EXISTS (SELECT 1 FROM model_profiles WHERE id = :profile_id))
                   RETURNING *""",
                {
                    **changes.model_dump(),
                    "seat": seat,
                    "set_persona": "persona" in changes.model_fields_set,
                },
            ).fetchone()
        return SeatBinding(**dict(row)) if row else None
