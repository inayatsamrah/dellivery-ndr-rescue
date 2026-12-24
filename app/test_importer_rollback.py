
import json
import tempfile
from pathlib import Path

from app.database import initialize_database, get_connection
from app.ndr_importer import import_ndrs, DEFAULT_SOURCE


def main():

    print("Starting rollback test...")

    with tempfile.TemporaryDirectory() as temp_dir:

        temp_dir = Path(temp_dir)

        test_db = temp_dir / "rollback_test.db"
        test_source = temp_dir / "invalid_events.jsonl"

        # Create an isolated database.
        initialize_database(test_db)

        # First record is valid; second record is deliberately invalid.
        with DEFAULT_SOURCE.open("r", encoding="utf-8") as source:
            valid_record = source.readline()

        with test_source.open("w", encoding="utf-8") as output:
            output.write(valid_record)
            output.write('{"invalid_json": \n')

        try:
            import_ndrs(
                source_file=test_source,
                db_path=test_db
            )

            raise AssertionError("Expected import failure did not occur")

        except Exception as error:

            print("Import failure detected:", type(error).__name__)

        # Check the temporary database.
        connection = get_connection(test_db)

        try:
            total = connection.execute(
                "SELECT COUNT(*) FROM ndr_cases"
            ).fetchone()[0]

            run = connection.execute(
                "SELECT status, inserted_count FROM import_runs"
            ).fetchone()

            print("NDR records after rollback:", total)
            print("Import status:", run["status"])
            print("Recorded inserted count:", run["inserted_count"])

            assert total == 0
            assert run["status"] == "failed"
            assert run["inserted_count"] == 0

            print("\nROLLBACK TEST PASSED")

        finally:
            connection.close()


if __name__ == "__main__":
    main()
