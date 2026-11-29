"""Small checks you can run on your laptop:  python -m unittest"""

import unittest

from app.db import connection_settings
from app.main import home_page


class HomePageTest(unittest.TestCase):
    def test_shows_the_team_and_the_count(self) -> None:
        page = home_page("Lumen", 3)
        self.assertIn("Hello from Lumen", page)
        self.assertIn("visited 3 times", page)

    def test_works_without_a_database(self) -> None:
        self.assertIn("No database connected yet", home_page("Lumen", None))

    def test_team_names_are_escaped(self) -> None:
        self.assertIn("&lt;b&gt;", home_page("<b>", None))


class DatabaseSettingsTest(unittest.TestCase):
    def test_a_local_database_without_encryption(self) -> None:
        settings = connection_settings("postgresql://me:pw@localhost:5432/app?sslmode=disable")
        self.assertEqual(settings["database"], "app")
        self.assertIsNone(settings["ssl_context"])

    def test_unverified_encryption_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            connection_settings("postgresql://me:pw@db:5432/app?sslmode=require")


if __name__ == "__main__":
    unittest.main()
