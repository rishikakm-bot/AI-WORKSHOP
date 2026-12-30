import os
from uuid import UUID

from dotenv import load_dotenv
from flask import Flask, jsonify, request
from postgrest import APIError
from supabase import Client, create_client

load_dotenv()

app = Flask(__name__)

supabase: Client = create_client(
    os.environ.get("SUPABASE_URL"),
    os.environ.get("SUPABASE_PUBLISHABLE_KEY"),
)


# Public API: permit browser clients hosted on any origin.
@app.after_request
def add_cors_headers(response):
    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
    response.headers["Access-Control-Allow-Headers"] = "Content-Type"
    return response


def valid_uuid(value):
    """Return a normalized UUID string, or None for invalid input."""
    try:
        return str(UUID(str(value)))
    except (TypeError, ValueError, AttributeError):
        return None


def api_error(error, status=500):
    return jsonify({"error": str(getattr(error, "message", error))}), status


@app.get("/")
def index():
    return jsonify({"message": "Events API", "endpoints": [
        "GET /api/events",
        "GET /api/events/<id>",
        "POST /api/registrations",
        "GET /api/me/registrations?user_id=<uuid>",
        "GET /api/events/<id>/registrations",
    ]})


@app.get("/api/events")
def list_events():
    try:
        response = supabase.table("events").select("*").execute()
        return jsonify(response.data), 200
    except APIError as error:
        return api_error(error)


@app.get("/api/events/<event_id>")
def get_event(event_id):
    event_id = valid_uuid(event_id)
    if not event_id:
        return jsonify({"error": "event id must be a valid UUID"}), 400

    try:
        response = (supabase.table("events").select("*")
                    .eq("id", event_id).maybe_single().execute())
        if not response.data:
            return jsonify({"error": "Event not found"}), 404
        return jsonify(response.data), 200
    except APIError as error:
        return api_error(error)


@app.post("/api/registrations")
def create_registration():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "Request body must be a JSON object"}), 400

    user_id = valid_uuid(payload.get("user_id"))
    event_id = valid_uuid(payload.get("event_id"))
    if not user_id or not event_id:
        return jsonify({"error": "user_id and event_id must be valid UUIDs"}), 400

    try:
        event_result = (supabase.table("events").select("id,capacity,status")
                        .eq("id", event_id).maybe_single().execute())
        if not event_result.data:
            return jsonify({"error": "Event not found"}), 404
        event = event_result.data
        status = (event.get("status") or "open").lower()
        if status in {"closed", "cancelled", "canceled", "completed", "archived"}:
            return jsonify({"error": "Event is not open for registration"}), 409

        existing = (supabase.table("registrations").select("id")
                    .eq("user_id", user_id).eq("event_id", event_id).execute())
        if existing.data:
            return jsonify({"error": "User is already registered for this event"}), 409

        capacity = event.get("capacity")
        if capacity is not None:
            registrations = (supabase.table("registrations").select("id")
                             .eq("event_id", event_id).execute())
            if len(registrations.data) >= capacity:
                return jsonify({"error": "Event is at capacity"}), 409

        created = (supabase.table("registrations")
                   .insert({"user_id": user_id, "event_id": event_id})
                   .execute())
        registration = created.data[0] if created.data else None
        return jsonify(registration), 201
    except APIError as error:
        # A database uniqueness constraint can catch concurrent duplicate posts.
        message = str(getattr(error, "message", error))
        if "duplicate" in message.lower() or "unique" in message.lower():
            return jsonify({"error": "User is already registered for this event"}), 409
        return api_error(error)


@app.get("/api/me/registrations")
def get_user_registrations():
    # No authentication is used; callers identify the user by public UUID.
    user_id = valid_uuid(request.args.get("user_id"))
    if not user_id:
        return jsonify({"error": "user_id query parameter must be a valid UUID"}), 400

    try:
        response = (supabase.table("registrations").select("*")
                    .eq("user_id", user_id).execute())
        return jsonify(response.data), 200
    except APIError as error:
        return api_error(error)


@app.get("/api/events/<event_id>/registrations")
def get_event_registrations(event_id):
    event_id = valid_uuid(event_id)
    if not event_id:
        return jsonify({"error": "event id must be a valid UUID"}), 400

    try:
        event = (supabase.table("events").select("id")
                 .eq("id", event_id).maybe_single().execute())
        if not event.data:
            return jsonify({"error": "Event not found"}), 404
        response = (supabase.table("registrations").select("*")
                    .eq("event_id", event_id).execute())
        return jsonify(response.data), 200
    except APIError as error:
        return api_error(error)


if __name__ == "__main__":
    app.run(debug=True)
