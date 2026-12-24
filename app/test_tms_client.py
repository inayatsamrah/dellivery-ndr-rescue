
from app.tms_client import TMSClient, TMSError


def main():

    print("Connecting to TMS sandbox...")

    try:
        with TMSClient() as tms:

            print("\n1. Checking existing NDRs")

            result = tms.get_ndr_page(
                page=1,
                per_page=5,
                status="open",
            )

            print("Total NDRs:", result.get("total"))
            print("Records returned:", len(result.get("data", [])))

            if result.get("data"):
                awb = result["data"][0]["awb"]

                print("\n2. Checking shipment:", awb)

                shipment = tms.get_shipment(awb)

                print("Shipment status:", shipment.get("status"))
                print("Payment mode:", shipment.get("payment_mode"))

            print("\nTMS READ TEST SUCCESSFUL")

    except TMSError as error:
        print("TMS API ERROR:", error)

    except Exception as error:
        print("APPLICATION ERROR:", error)


if __name__ == "__main__":
    main()
