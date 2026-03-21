from flask import Blueprint, request, jsonify
from services import ai_client

bp = Blueprint("ai_services", __name__, url_prefix="/ai")


@bp.route("/mcq_variant", methods=["POST"])
def mcq_variant():
    data = request.get_json(force=True)
    text = data.get("question", "")
    variant = ai_client.generate_mcq_variant(text)
    return jsonify({"variant": variant})




