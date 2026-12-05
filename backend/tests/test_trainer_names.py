import unittest

try:
    from fastapi import HTTPException
    from sqlalchemy import create_engine, text
    from sqlalchemy.exc import IntegrityError
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from api.auth import CreateUserRequest, UpdateUserRequest, change_username, create_user, update_user
    from database import Base, ensure_unique_trainer_names
    from models import User
    from services.restore_sql_guard import check_restore_sql
    from services.trainer_names import TrainerNameError, clean_trainer_name
    DEPS_AVAILABLE = True
except ModuleNotFoundError:
    DEPS_AVAILABLE = False


@unittest.skipUnless(DEPS_AVAILABLE, "FastAPI is not installed")
class CleanTrainerNameTests(unittest.TestCase):
    def test_ordinary_names_pass(self):
        for name in ("Ash", "Prof Oak", "Zoë", "サトシ", "Анна", "Red \u2764\ufe0f", "Misty \U0001F31F"):
            self.assertEqual(clean_trainer_name(f"  {name} "), name)

    def test_decomposed_accents_are_composed(self):
        self.assertEqual(clean_trainer_name("Zoe\u0308"), "Zo\u00eb")

    def test_invisible_control_and_lookalike_characters_are_refused(self):
        for name in (
            "As\u200bh", "Ash\u202e", "A\x00sh", "Ash\nKetchum", "Ash\u00a0K", "Ash\u3164", "As\u034fh",
            "Ash\ufe0f", "Ash  K", "\uff21sh", "\ue000Ash",
        ):
            with self.assertRaises(TrainerNameError, msg=repr(name)):
                clean_trainer_name(name)

    def test_length(self):
        for name in (None, "", " a ", "a" * 33, 5):
            with self.assertRaises(TrainerNameError, msg=repr(name)):
                clean_trainer_name(name)


@unittest.skipUnless(DEPS_AVAILABLE, "FastAPI is not installed")
class TrainerNameEndpointTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()
        self.addCleanup(self.db.close)
        self.admin = self._add("jules", "admin")
        self.bob = self._add("bob")

    def _add(self, name, role="trainer"):
        user = User(username=name, hashed_password="x", role=role, is_active=True)
        self.db.add(user)
        self.db.commit()
        return user

    def assertRefused(self, status, call):
        with self.assertRaises(HTTPException) as ctx:
            call()
        self.assertEqual(ctx.exception.status_code, status)

    def test_own_name_change(self):
        self.assertRefused(409, lambda: change_username({"username": "Jules"}, self.bob, self.db))
        self.assertRefused(400, lambda: change_username({"username": "jul\u200bes"}, self.bob, self.db))
        self.assertEqual(change_username({"username": "Bob"}, self.bob, self.db)["username"], "Bob")

    def test_admin_create_and_edit(self):
        password = "a long enough password"
        self.assertRefused(400, lambda: create_user(CreateUserRequest(username="BOB", password=password), self.admin, self.db))
        self.assertRefused(400, lambda: create_user(CreateUserRequest(username="a\u200bb", password=password), self.admin, self.db))
        self.assertRefused(409, lambda: update_user(self.bob.id, UpdateUserRequest(username="JULES"), self.admin, self.db))
        self.assertEqual(
            update_user(self.bob.id, UpdateUserRequest(username="Brock"), self.admin, self.db)["username"], "Brock"
        )

    def test_a_name_older_than_the_rules_can_be_saved_unchanged(self):
        legacy = self._add("JULES")
        update_user(legacy.id, UpdateUserRequest(username="JULES", role="trainer"), self.admin, self.db)
        self.assertEqual(change_username({"username": "JULES"}, legacy, self.db)["username"], "JULES")

    def test_index_refuses_case_only_duplicates(self):
        self.assertTrue(ensure_unique_trainer_names(self.engine))
        self.assertTrue(ensure_unique_trainer_names(self.engine))  # every start
        with self.assertRaises(IntegrityError):
            self._add("BOB")
        self.db.rollback()

    def test_existing_duplicates_are_logged_and_the_index_is_skipped(self):
        twin = self._add("Bob")
        with self.assertLogs("database", level="WARNING") as logs:
            self.assertFalse(ensure_unique_trainer_names(self.engine))
        self.assertIn(f"'Bob' (user id {twin.id})", logs.output[0])
        self.assertIn(f"'bob' (user id {self.bob.id})", logs.output[0])
        with self.engine.connect() as conn:
            names = conn.execute(text("SELECT username FROM users ORDER BY id")).scalars().all()
            indexes = conn.execute(text("SELECT name FROM sqlite_master WHERE type = 'index'")).scalars().all()
        self.assertEqual(names, ["jules", "bob", "Bob"])  # nobody was renamed
        self.assertNotIn("ux_users_username_lower", indexes)

        update_user(twin.id, UpdateUserRequest(username="Bobby"), self.admin, self.db)
        self.assertTrue(ensure_unique_trainer_names(self.engine))

    def test_a_missing_table_does_not_stop_startup(self):
        with self.assertLogs("database", level="WARNING"):
            self.assertFalse(ensure_unique_trainer_names(create_engine("sqlite://")))


@unittest.skipUnless(DEPS_AVAILABLE, "FastAPI is not installed")
class TrainerNameIndexRestoreTests(unittest.TestCase):
    def test_a_dump_holding_the_index_can_be_restored(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as folder:
            dump = Path(folder) / "dump.sql"
            dump.write_text(
                "CREATE UNIQUE INDEX ux_users_username_lower ON public.users USING btree (lower((username)::text));\n",
                encoding="utf-8",
            )
            check_restore_sql(dump)


if __name__ == "__main__":
    unittest.main()
