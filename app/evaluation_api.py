
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from app.conversation_engine import evaluate_classifier


class EvaluationHandler(BaseHTTPRequestHandler):

    def send_json(self, status_code, data):
        response = json.dumps(data).encode("utf-8")

        self.send_response(status_code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(response)))
        self.end_headers()
        self.wfile.write(response)

    def do_GET(self):

        if self.path == "/health":
            self.send_json(200, {
                "status": "healthy",
                "service": "Dellivery NDR Evaluation API"
            })
            return

        if self.path == "/evaluate":
            try:
                result = evaluate_classifier()

                # Do not expose customer messages or addresses.
                safe_mismatches = [
                    {
                        "expected": item["expected"],
                        "predicted": item["predicted"]
                    }
                    for item in result["mismatches"]
                ]

                self.send_json(200, {
                    "status": "success",
                    "total": result["total"],
                    "correct": result["correct"],
                    "incorrect": result["incorrect"],
                    "accuracy": result["accuracy"],
                    "mismatches": safe_mismatches
                })

            except Exception:
                self.send_json(500, {
                    "status": "error",
                    "message": "Evaluation could not be completed."
                })

            return

        self.send_json(404, {
            "status": "error",
            "message": "Endpoint not found."
        })

    def log_message(self, format, *args):
        # Avoid logging request details unnecessarily.
        return


def main():
    host = "0.0.0.0"
    port = int(os.getenv("PORT", os.getenv("API_PORT", "8000")))

    server = ThreadingHTTPServer(
        (host, port),
        EvaluationHandler
    )

    print(f"Evaluation API running at http://{host}:{port}")
    print("Health endpoint: /health")
    print("Evaluation endpoint: /evaluate")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping Evaluation API...")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
