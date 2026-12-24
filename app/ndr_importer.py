
import json
from pathlib import Path

from app.database import get_connection, DB_PATH, utc_now


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SOURCE = ROOT / "ndr_events.jsonl"


class NDRImportError(Exception):
    """Raised when an NDR import cannot be completed."""


def validate_record(record):
    """Validate the structure of an NDR event."""

    required = [
        "ndr_id",
        "awb",
        "brand",
        "reason_code",
        "attempt_no",
        "attempted_at",
        "payment_mode",
        "cod_amount",
        "customer",
        "address",
        "items",
    ]

    if not isinstance(record, dict):
        raise NDRImportError("Invalid record structure")

    for field in required:
        if field not in record or record[field] is None:
            raise NDRImportError("Missing required field")

    customer = record["customer"]
    address = record["address"]

    if not isinstance(customer, dict):
        raise NDRImportError("Invalid customer structure")

    if not isinstance(address, dict):
        raise NDRImportError("Invalid address structure")

    for field in ["name", "phone"]:
        if not customer.get(field):
            raise NDRImportError("Missing customer field")

    for field in ["line1", "city", "pincode"]:
        if not address.get(field):
            raise NDRImportError("Missing address field")

    if not isinstance(record["items"], list):
        raise NDRImportError("Invalid items structure")

    if not isinstance(record["ndr_id"], str):
        raise NDRImportError("Invalid NDR ID")

    if not isinstance(record["awb"], str):
        raise NDRImportError("Invalid AWB")


def import_ndrs(source_file=DEFAULT_SOURCE, db_path=DB_PATH):
    """Import NDR events into SQLite safely."""

    source_file = Path(source_file)

    if not source_file.is_file():
        raise FileNotFoundError(
            "NDR source file was not found"
        )

    connection = get_connection(db_path)

    started_at = utc_now()

    cursor = connection.execute(
        """
        INSERT INTO import_runs (
            source_file,
            started_at,
            status
        )
        VALUES (?, ?, ?)
        """,
        (source_file.name, started_at, "running"),
    )

    run_id = cursor.lastrowid
    connection.commit()

    records_read = 0
    inserted_count = 0
    skipped_count = 0
    line_number = 0

    try:

        # One transaction for the complete import.
        # Failed imports roll back all inserted NDR records.

        with connection:

            with source_file.open(
                "r",
                encoding="utf-8"
            ) as file:

                for line_number, line in enumerate(file, start=1):

                    if not line.strip():
                        continue

                    records_read += 1

                    try:
                        record = json.loads(line)
                        validate_record(record)

                    except (json.JSONDecodeError, NDRImportError):
                        raise NDRImportError(
                            f"Invalid record at line {line_number}"
                        )

                    ndr_id = record["ndr_id"]
                    awb = record["awb"]

                    # Check whether this NDR ID already exists.

                    existing_ndr = connection.execute(
                        """
                        SELECT awb
                        FROM ndr_cases
                        WHERE ndr_id = ?
                        """,
                        (ndr_id,),
                    ).fetchone()

                    if existing_ndr:

                        if existing_ndr["awb"] != awb:
                            raise NDRImportError(
                                f"NDR ID conflict at line {line_number}"
                            )

                        skipped_count += 1
                        continue

                    # An AWB cannot belong to another NDR ID.

                    existing_awb = connection.execute(
                        """
                        SELECT ndr_id
                        FROM ndr_cases
                        WHERE awb = ?
                        """,
                        (awb,),
                    ).fetchone()

                    if existing_awb:
                        raise NDRImportError(
                            f"AWB conflict at line {line_number}"
                        )

                    customer = record["customer"]
                    address = record["address"]

                    connection.execute(
                        """
                        INSERT INTO ndr_cases (
                            ndr_id,
                            awb,
                            brand,
                            reason_code,
                            courier_remark,
                            attempt_no,
                            attempted_at,
                            payment_mode,
                            cod_amount,
                            customer_name,
                            customer_phone,
                            preferred_language,
                            address_line1,
                            city,
                            pincode,
                            items_json,
                            imported_at
                        )
                        VALUES (
                            ?, ?, ?, ?, ?, ?, ?, ?, ?,
                            ?, ?, ?, ?, ?, ?, ?, ?
                        )
                        """,
                        (
                            ndr_id,
                            awb,
                            record["brand"],
                            record["reason_code"],
                            record.get("courier_remark"),
                            record["attempt_no"],
                            record["attempted_at"],
                            record["payment_mode"],
                            record["cod_amount"],
                            customer["name"],
                            customer["phone"],
                            customer.get("preferred_language"),
                            address["line1"],
                            address["city"],
                            address["pincode"],
                            json.dumps(
                                record["items"],
                                ensure_ascii=False
                            ),
                            utc_now(),
                        ),
                    )

                    inserted_count += 1

            connection.execute(
                """
                UPDATE import_runs
                SET
                    completed_at = ?,
                    records_read = ?,
                    inserted_count = ?,
                    skipped_count = ?,
                    status = ?
                WHERE id = ?
                """,
                (
                    utc_now(),
                    records_read,
                    inserted_count,
                    skipped_count,
                    "success",
                    run_id,
                ),
            )

        return {
            "run_id": run_id,
            "records_read": records_read,
            "inserted": inserted_count,
            "skipped": skipped_count,
            "status": "success",
        }

    except Exception as error:

        # NDR inserts have been rolled back.
        # Preserve the failed import history.

        connection.execute(
            """
            UPDATE import_runs
            SET
                completed_at = ?,
                records_read = ?,
                inserted_count = 0,
                skipped_count = 0,
                status = ?,
                error_message = ?
            WHERE id = ?
            """,
            (
                utc_now(),
                records_read,
                "failed",
                f"{type(error).__name__} at line {line_number}",
                run_id,
            ),
        )

        connection.commit()
        raise

    finally:
        connection.close()
