
import json
import os
import logging
import tempfile

from datetime import datetime
from pathlib import Path
from threading import Lock

import paho.mqtt.client as mqtt


# ==========================================
# MQTT設定
# ==========================================

# MQTTブローカーのIPアドレス
# Mac自身でMosquittoを動かす場合
MQTT_BROKER = "127.0.0.1"
MQTT_PORT = 1883

# MQTTトピック
MQTT_TOPIC_RECEIVE = "factory/ble/raw"
MQTT_TOPIC_FORWARD = "factory/ble/forward"

# MQTT認証（必要に応じて設定）
MQTT_USERNAME = None
MQTT_PASSWORD = None

# ==========================================
# ログ保存設定
# ==========================================

# Mac本体のホームディレクトリに保存
# 例: /Users/username/ble/2026/1116.json
LOG_BASE_DIR = Path.home() / "ble"

# 同時書き込み防止
log_lock = Lock()

# ==========================================
# ログ出力設定
# ==========================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s"
)

logger = logging.getLogger(__name__)


# ==========================================
# 保存先ファイル取得
# ==========================================

def get_log_path():

    now = datetime.now()

    # 年フォルダ
    year = now.strftime("%Y")

    # MMDD.json
    filename = now.strftime("%m%d") + ".json"

    year_dir = LOG_BASE_DIR / year

    year_dir.mkdir(
        parents=True,
        exist_ok=True
    )

    return year_dir / filename


# ==========================================
# JSONログ保存
# ==========================================

def save_log(data):

    with log_lock:

        filepath = get_log_path()

        # 既存のJSONを読み込む
        if filepath.exists():

            with open(
                filepath,
                "r",
                encoding="utf-8"
            ) as f:

                logs = json.load(f)

            if not isinstance(logs, list):
                raise ValueError(
                    "Log file must contain a JSON array"
                )

        else:
            logs = []

        # 受信時刻を追加
        record = {
            "received_at": datetime.now().isoformat(
                timespec="milliseconds"
            ),
            "data": data
        }

        logs.append(record)

        # 一時ファイルを使用して安全に保存
        temp_path = None

        try:

            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=filepath.parent,
                suffix=".tmp",
                delete=False
            ) as f:

                temp_path = f.name

                json.dump(
                    logs,
                    f,
                    ensure_ascii=False,
                    indent=4
                )

                f.flush()
                os.fsync(f.fileno())

            # 保存完了後にファイルを置き換える
            os.replace(
                temp_path,
                filepath
            )

        finally:

            if (
                temp_path
                and os.path.exists(temp_path)
            ):
                os.remove(temp_path)

        logger.info(
            f"Saved: {filepath}"
        )

        return record


# ==========================================
# MQTT接続時
# ==========================================

def on_connect(
    client,
    userdata,
    flags,
    reason_code,
    properties
):

    if reason_code == 0:

        logger.info("MQTT connected")

        client.subscribe(
            MQTT_TOPIC_RECEIVE,
            qos=1
        )

        logger.info(
            f"Subscribed: {MQTT_TOPIC_RECEIVE}"
        )

    else:

        logger.error(
            f"MQTT connection failed: {reason_code}"
        )


# ==========================================
# MQTT切断時
# ==========================================

def on_disconnect(
    client,
    userdata,
    disconnect_flags,
    reason_code,
    properties
):

    logger.warning(
        f"MQTT disconnected: {reason_code}"
    )


# ==========================================
# MQTTメッセージ受信時
# ==========================================

def on_message(client, userdata, msg):

    # --------------------------------------
    # JSONデータ受信
    # --------------------------------------

    try:

        payload = msg.payload.decode(
            "utf-8"
        )

        data = json.loads(
            payload
        )

        logger.info(
            f"Received BLE data: {data}"
        )

    except (
        UnicodeDecodeError,
        json.JSONDecodeError
    ) as e:

        logger.error(
            f"Invalid JSON: {e}"
        )

        return

    # --------------------------------------
    # Mac本体にJSON保存
    # --------------------------------------

    try:

        record = save_log(data)

    except Exception as e:

        logger.error(
            f"Failed to save log: {e}"
        )

        return

    # --------------------------------------
    # 別PC向けにMQTT転送
    # --------------------------------------

    try:

        message = json.dumps(
            record,
            ensure_ascii=False
        )

        result = client.publish(
            MQTT_TOPIC_FORWARD,
            payload=message,
            qos=1,
            retain=False
        )

        if result.rc == mqtt.MQTT_ERR_SUCCESS:

            logger.info(
                "MQTT forward queued"
            )

        else:

            logger.error(
                f"MQTT forward failed: {result.rc}"
            )

    except Exception as e:

        logger.error(
            f"MQTT forward error: {e}"
        )


# ==========================================
# メイン処理
# ==========================================

def main():

    # Mac本体に保存先を作成
    LOG_BASE_DIR.mkdir(
        parents=True,
        exist_ok=True
    )

    logger.info(
        f"Log directory: {LOG_BASE_DIR}"
    )

    # MQTTクライアント作成
    client = mqtt.Client(
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
        client_id="ble_logger"
    )

    # MQTT認証
    if MQTT_USERNAME:

        client.username_pw_set(
            MQTT_USERNAME,
            MQTT_PASSWORD
        )

    # コールバック設定
    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    client.on_message = on_message

    # 自動再接続設定
    client.reconnect_delay_set(
        min_delay=1,
        max_delay=30
    )

    logger.info(
        "Starting MQTT BLE server"
    )

    try:

        client.connect(
            MQTT_BROKER,
            MQTT_PORT,
            keepalive=60
        )

        client.loop_forever(
            retry_first_connection=True
        )

    except KeyboardInterrupt:

        logger.info(
            "Stopping MQTT server"
        )

    except Exception as e:

        logger.error(
            f"MQTT error: {e}"
        )

    finally:

        client.disconnect()

        logger.info(
            "MQTT server stopped"
        )


if __name__ == "__main__":
    main()
