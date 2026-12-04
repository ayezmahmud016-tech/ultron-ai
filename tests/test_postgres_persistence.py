import unittest
from ultron_core.postgres_persistence import PostgresConfigurationError, validate_database_url


class PostgresConfigurationTests(unittest.TestCase):
    def test_accepts_postgresql_url_with_credentials(self):
        value = "postgresql://ultron_app:example@db.example.supabase.co:5432/postgres"
        self.assertEqual(validate_database_url(value), value)

    def test_rejects_non_postgres_url(self):
        with self.assertRaises(PostgresConfigurationError):
            validate_database_url("https://example.invalid")

    def test_rejects_missing_password(self):
        with self.assertRaises(PostgresConfigurationError):
            validate_database_url("postgresql://ultron_app@db.example.supabase.co/postgres")

    def test_rejects_explicitly_disabled_ssl(self):
        with self.assertRaises(PostgresConfigurationError):
            validate_database_url("postgresql://ultron_app:example@db.example.supabase.co/postgres?sslmode=disable")


if __name__ == "__main__":
    unittest.main()
