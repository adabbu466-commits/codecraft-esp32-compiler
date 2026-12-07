
from flask import Flask, request, jsonify

app = Flask(__name__)

@app.route("/", methods=["GET"])
def home():
    return jsonify({
        "app": "CodeCraft ESP32 Cloud Compiler",
        "status": "online",
        "version": "1.0"
    })

@app.route("/health", methods=["GET"])
def health():
    return jsonify({
        "status": "healthy",
        "compiler": "not_configured"
    })

@app.route("/compile", methods=["POST"])
def compile_code():

    data = request.get_json(silent=True) or {}

    code = data.get("code", "")
    board = data.get("board", "esp32")

    if not isinstance(code, str) or not code.strip():
        return jsonify({
            "success": False,
            "error": "Source code is empty"
        }), 400

    if board != "esp32":
        return jsonify({
            "success": False,
            "error": "Unsupported board"
        }), 400

    if len(code) > 100000:
        return jsonify({
            "success": False,
            "error": "Code size limit exceeded"
        }), 413

    return jsonify({
        "success": False,
        "status": "compiler_not_configured",
        "message": "ESP32 compiler will be connected in the next stage."
    }), 501


if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=8080
    )
