import base64
import glob
import hmac
import json
import os
import shutil
import subprocess
import tempfile
import time

from flask import Flask, request, jsonify

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 60 * 1024

MAX_CODE_SIZE = 50_000
COMPILE_TIMEOUT = 300
ESP32_FQBN = "esp32:esp32:esp32"
ARDUINO_CONFIG_DIR = "/opt/arduino"


@app.route("/", methods=["GET"])
def home():
    return jsonify({
        "app": "CodeCraft ESP32 Cloud Compiler",
        "status": "online",
        "version": "2.3"
    })


@app.route("/health", methods=["GET"])
def health():
    cli = shutil.which("arduino-cli")
    core_ready = False

    if cli:
        try:
            result = subprocess.run(
                [cli, "--config-dir", ARDUINO_CONFIG_DIR, "core", "list"],
                capture_output=True,
                text=True,
                timeout=20,
                check=False
            )
            core_ready = (
                result.returncode == 0
                and "esp32:esp32" in (result.stdout or "")
            )
        except (subprocess.TimeoutExpired, OSError):
            core_ready = False

    healthy = bool(cli and core_ready)
    return jsonify({
        "status": "healthy" if healthy else "unavailable",
        "compiler": "ready" if cli else "not installed",
        "esp32_core": "ready" if core_ready else "not installed"
    }), 200 if healthy else 503


def check_api_key():
    expected_key = os.environ.get("CODECRAFT_API_KEY", "")
    provided_key = request.headers.get("Authorization", "")

    if not expected_key:
        return False, "API key is not configured"

    return (
        hmac.compare_digest(provided_key, "Bearer " + expected_key),
        "Unauthorized"
    )


def collect_flash_files(output_dir):
    """Read every binary referenced by the ESP32 esptool flash manifest."""
    manifest_paths = glob.glob(
        os.path.join(output_dir, "**", "flasher_args.json"),
        recursive=True
    )
    output_root = os.path.realpath(output_dir)

    for manifest_path in manifest_paths:
        try:
            with open(manifest_path, "r", encoding="utf-8") as file:
                manifest = json.load(file)
        except (OSError, json.JSONDecodeError):
            continue

        flash_map = manifest.get("flash_files")
        if not isinstance(flash_map, dict) or not flash_map:
            continue

        manifest_dir = os.path.dirname(os.path.realpath(manifest_path))
        firmware_files = []

        for address, filename in flash_map.items():
            if not isinstance(address, str) or not isinstance(filename, str):
                continue

            possible_paths = (
                filename,
                os.path.join(manifest_dir, filename),
                os.path.join(output_root, filename)
            )
            resolved_path = None

            for possible_path in possible_paths:
                candidate = os.path.realpath(possible_path)
                try:
                    inside_output = os.path.commonpath(
                        [output_root, candidate]
                    ) == output_root
                except ValueError:
                    inside_output = False

                if inside_output and os.path.isfile(candidate):
                    resolved_path = candidate
                    break

            if resolved_path is None:
                raise FileNotFoundError(
                    "A firmware binary referenced by flasher_args.json is missing"
                )

            with open(resolved_path, "rb") as file:
                binary = file.read()

            firmware_files.append({
                "address": address,
                "name": os.path.basename(resolved_path),
                "size_bytes": len(binary),
                "firmware_base64": base64.b64encode(binary).decode("ascii")
            })

        if firmware_files:
            try:
                firmware_files.sort(
                    key=lambda item: int(item["address"], 0)
                )
            except ValueError:
                pass
            return firmware_files, manifest

    # Arduino CLI may emit a complete merged image without flasher_args.json.
    # The merged image includes bootloader, partition table and app at final offsets.
    merged_paths = glob.glob(
        os.path.join(output_root, "**", "*.merged.bin"),
        recursive=True
    )
    for merged_path in merged_paths:
        candidate = os.path.realpath(merged_path)
        try:
            inside_output = os.path.commonpath([output_root, candidate]) == output_root
        except ValueError:
            inside_output = False

        if not inside_output or not os.path.isfile(candidate):
            continue

        with open(candidate, "rb") as file:
            binary = file.read()
        if not binary:
            continue

        return [{
            "address": "0x0",
            "name": os.path.basename(candidate),
            "size_bytes": len(binary),
            "firmware_base64": base64.b64encode(binary).decode("ascii")
        }], {
            "extra_esptool_args": {"chip": "esp32"},
            "format": "merged"
        }

    # Fallback: Arduino CLI can emit a complete merged image without a
    # flasher_args.json manifest. It contains bootloader, partitions and app
    # at their final offsets, so it is flashed as one image from address 0x0.
    merged_paths = glob.glob(
        os.path.join(output_root, "**", "*.merged.bin"),
        recursive=True
    )
    for merged_path in merged_paths:
        candidate = os.path.realpath(merged_path)
        try:
            inside_output = os.path.commonpath([output_root, candidate]) == output_root
        except ValueError:
            inside_output = False
        if not inside_output or not os.path.isfile(candidate):
            continue
        with open(candidate, "rb") as file:
            binary = file.read()
        if binary:
            return [{
                "address": "0x0",
                "name": os.path.basename(candidate),
                "size_bytes": len(binary),
                "firmware_base64": base64.b64encode(binary).decode("ascii")
            }], {
                "extra_esptool_args": {"chip": "esp32"},
                "format": "merged"
            }

    return [], None


@app.route("/compile", methods=["POST"])
def compile_code():
    authorized, auth_error = check_api_key()

    if not authorized:
        status_code = (
            503 if auth_error == "API key is not configured"
            else 401
        )
        return jsonify({
            "success": False,
            "error": auth_error
        }), status_code

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({
            "success": False,
            "error": "Invalid JSON request"
        }), 400

    code = data.get("code", "")
    board = data.get("board", "esp32")

    if not isinstance(code, str) or not code.strip():
        return jsonify({
            "success": False,
            "error": "Source code is empty"
        }), 400

    if len(code.encode("utf-8")) > MAX_CODE_SIZE:
        return jsonify({
            "success": False,
            "error": "Code size limit exceeded"
        }), 413

    if board != "esp32":
        return jsonify({
            "success": False,
            "error": "Unsupported board"
        }), 400

    arduino_cli = shutil.which("arduino-cli")
    if not arduino_cli:
        return jsonify({
            "success": False,
            "error": "Arduino CLI is not installed"
        }), 503

    started = time.time()

    try:
        with tempfile.TemporaryDirectory(prefix="codecraft_") as workdir:
            sketch_dir = os.path.join(workdir, "CodeCraft")
            output_dir = os.path.join(workdir, "build")
            os.makedirs(sketch_dir, exist_ok=True)
            os.makedirs(output_dir, exist_ok=True)

            sketch_file = os.path.join(sketch_dir, "CodeCraft.ino")
            with open(sketch_file, "w", encoding="utf-8") as file:
                file.write(code)

            command = [
                arduino_cli,
                "--config-dir",
                ARDUINO_CONFIG_DIR,
                "compile",
                "--fqbn",
                ESP32_FQBN,
                "--output-dir",
                output_dir,
                sketch_dir
            ]

            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=COMPILE_TIMEOUT,
                check=False,
                shell=False
            )

            logs = (
                (result.stdout or "") + "\\n" + (result.stderr or "")
            ).strip()

            if result.returncode != 0:
                return jsonify({
                    "success": False,
                    "status": "compile_failed",
                    "error": "ESP32 compilation failed",
                    "logs": logs[-12000:]
                }), 422

            firmware_files, manifest = collect_flash_files(output_dir)
            if not firmware_files:
                return jsonify({
                    "success": False,
                    "status": "flash_layout_missing",
                    "error": "Compilation completed, but the ESP32 flash manifest or firmware binaries were not found",
                    "logs": logs[-12000:]
                }), 500

            app_firmware = next(
                (
                    item for item in firmware_files
                    if item["name"].endswith(".ino.bin") or item["name"].endswith(".merged.bin") or item["name"].endswith(".merged.bin")
                ),
                None
            )

            if app_firmware is None:
                return jsonify({
                    "success": False,
                    "status": "application_firmware_missing",
                    "error": "The application firmware was not found in the flash manifest",
                    "logs": logs[-12000:]
                }), 500

            return jsonify({
                "success": True,
                "status": "build_success",
                "firmware_name": app_firmware["name"],
                "firmware_base64": app_firmware["firmware_base64"],
                "firmware_files": firmware_files,
                "flash_manifest": {
                    "chip": manifest.get(
                        "extra_esptool_args", {}
                    ).get("chip", "esp32"),
                    "file_count": len(firmware_files),
                    "format": manifest.get("format", "flash_manifest")
                },
                "build_time_seconds": round(time.time() - started, 2),
                "logs": logs[-12000:]
            }), 200

    except subprocess.TimeoutExpired:
        app.logger.exception("ESP32 compilation timed out")
        return jsonify({
            "success": False,
            "status": "timeout",
            "error": "Compilation exceeded 300 seconds",
            "logs": "ESP32 compiler timed out."
        }), 408

    except FileNotFoundError as error:
        app.logger.exception("ESP32 firmware packaging failed")
        return jsonify({
            "success": False,
            "status": "firmware_packaging_error",
            "error": str(error)
        }), 500

    except Exception:
        app.logger.exception("Compilation error")
        return jsonify({
            "success": False,
            "status": "server_error",
            "error": "Compilation service failed"
        }), 500


@app.errorhandler(413)
def request_too_large(error):
    return jsonify({
        "success": False,
        "error": "Request is too large"
    }), 413


if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=int(os.environ.get("PORT", 8080))
    )
