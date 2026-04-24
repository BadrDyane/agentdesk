"""
Submit a ticket via the HTTP API (not directly to DB).
This ensures the agent loop runs inside uvicorn's process,
which is required for SSE events to reach subscribers.

Usage:  python -m app.scripts.submit_ticket <subject> <body> <email>
"""
import sys
import httpx


def main():
    if len(sys.argv) < 4:
        print("Usage: python -m app.scripts.submit_ticket <subject> <body> <email>")
        sys.exit(1)

    subject = sys.argv[1]
    body = sys.argv[2]
    email = sys.argv[3]

    # Inside the container, the backend is at localhost:8000
    r = httpx.post(
        "http://localhost:8000/api/tickets/",
        json={
            "subject": subject,
            "body": body,
            "customer_email": email,
        },
        timeout=10.0,
    )

    if r.status_code == 201:
        ticket = r.json()
        print(f"Ticket created: {ticket['id']}")
        print(f"Status: {ticket['status']}")
        print("Agent loop running in background...")
    else:
        print(f"Error: {r.status_code} {r.text}")


if __name__ == "__main__":
    main()