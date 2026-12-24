
from app.ndr_importer import import_ndrs


def main():

    print("Starting NDR import...")

    try:
        result = import_ndrs()

        print("\nNDR IMPORT SUCCESSFUL")
        print("---------------------")
        print("Import run:", result["run_id"])
        print("Records read:", result["records_read"])
        print("Inserted:", result["inserted"])
        print("Skipped:", result["skipped"])
        print("Status:", result["status"])

    except Exception as error:
        print("NDR IMPORT FAILED")
        print("Error type:", type(error).__name__)


if __name__ == "__main__":
    main()
