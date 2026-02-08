import json
import logging
import os
import sys
from datetime import datetime
from pathlib import Path

import requests
from dotenv import load_dotenv
from influxdb_client_3 import InfluxDBClient3

# --- LOGGING CONFIGURATION ---
LOG_FILE = "zenodo_export.log"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
logger = logging.getLogger(__name__)

# Load environment variables
load_dotenv()

# --- CONFIGURATION ---
INFLUX_CONFIG = {
    "url": os.getenv("INFLUX_CLUSTER_URL"),
    "org": os.getenv("INFLUX_ORGANIZATION_ID"),
    "token": os.getenv("INFLUX_TOKEN"),
    "bucket": os.getenv("INFLUX_BUCKET"),
}

ZENODO_CONFIG = {
    "base_url": os.getenv("ZENODO_BASE_URL", "https://zenodo.org"),
    "token": os.getenv("ZENODO_TOKEN"),
    "original_deposition_id": os.getenv("ZENODO_DEPOSITION_ID"),
}

INFLUX_QUERY = 'SELECT * FROM "soil"'
FILENAME = "soil_data_full_export.csv"
OUTPUT_DIR = "./data"
FILE_PATH = os.path.join(OUTPUT_DIR, FILENAME)


def ensure_directory():
    Path(OUTPUT_DIR).mkdir(parents=True, exist_ok=True)


def fetch_influx_data():
    """Holt den gesamten Datensatz aus InfluxDB."""
    logger.info("Fetching data from InfluxDB...")
    try:
        client = InfluxDBClient3(
            host=INFLUX_CONFIG["url"],
            token=INFLUX_CONFIG["token"],
            org=INFLUX_CONFIG["org"],
            database=INFLUX_CONFIG["bucket"],
        )
        reader = client.query(query=INFLUX_QUERY, language="sql")
        df = reader.to_pandas()
        if df.empty:
            logger.warning("No data found in InfluxDB query.")
            return False
        df.to_csv(FILE_PATH, index=False)
        logger.info(f"Data successfully saved to {FILE_PATH}")
        return True
    except Exception as e:
        logger.error(f"Error InfluxDB: {e}", exc_info=True)
        return False


def get_latest_deposition(depo_id):
    """Findet die aktuellste Version eines Datensatzes."""
    url = f"{ZENODO_CONFIG['base_url']}/api/deposit/depositions/{depo_id}"
    r = requests.get(url, params={"access_token": ZENODO_CONFIG["token"]})
    r.raise_for_status()

    latest_id = (
        r.json()["links"]["latest_draft"].split("/")[-1]
        if "latest_draft" in r.json()["links"]
        else depo_id
    )
    return latest_id


def create_new_version(latest_depo_id):
    """Erstellt einen neuen Entwurf basierend auf der letzten Version."""
    logger.info(f"Creating new version from baseline ID: {latest_depo_id}...")
    url = f"{ZENODO_CONFIG['base_url']}/api/deposit/depositions/{latest_depo_id}/actions/newversion"
    r = requests.post(url, params={"access_token": ZENODO_CONFIG["token"]})
    r.raise_for_status()

    new_version_url = r.json()["links"]["latest_draft"]
    r = requests.get(new_version_url, params={"access_token": ZENODO_CONFIG["token"]})
    return r.json()


def delete_old_files(deposition):
    """Löscht vorhandene Dateien im neuen Draft."""
    logger.info("Clearing old files from draft to prepare for update...")
    depo_id = deposition["id"]
    for file_obj in deposition.get("files", []):
        file_id = file_obj["id"]
        logger.debug(f"Deleting file: {file_obj['filename']} ({file_id})")
        url = f"{ZENODO_CONFIG['base_url']}/api/deposit/depositions/{depo_id}/files/{file_id}"
        requests.delete(url, params={"access_token": ZENODO_CONFIG["token"]})


def upload_file_to_zenodo(bucket_url):
    logger.info(f"Uploading updated file: {FILENAME}...")
    with open(FILE_PATH, "rb") as fp:
        r = requests.put(
            f"{bucket_url}/{FILENAME}",
            data=fp,
            params={"access_token": ZENODO_CONFIG["token"]},
        )
        r.raise_for_status()


def add_metadata_to_deposition(deposition_id):
    logger.info(f"Updating metadata for deposition {deposition_id}...")
    try:
        with open("metadata.json", "r", encoding="utf-8") as f:
            data = json.load(f)

        data["metadata"]["publication_date"] = datetime.now().strftime("%Y-%m-%d")
        data["metadata"]["version"] = datetime.now().strftime("%Y.%m.%d")

        url = f"{ZENODO_CONFIG['base_url']}/api/deposit/depositions/{deposition_id}"
        r = requests.put(
            url,
            params={"access_token": ZENODO_CONFIG["token"]},
            data=json.dumps(data),
            headers={"Content-Type": "application/json"},
        )
        r.raise_for_status()
    except FileNotFoundError:
        logger.error("metadata.json file not found!")
        raise


def publish_deposition(deposition_id):
    logger.info("Publishing new version on Zenodo...")
    url = f"{ZENODO_CONFIG['base_url']}/api/deposit/depositions/{deposition_id}/actions/publish"
    r = requests.post(url, params={"access_token": ZENODO_CONFIG["token"]})
    r.raise_for_status()
    return r.json()


def main():
    ensure_directory()
    logger.info("--- Starting Sync Process ---")

    try:
        if not fetch_influx_data():
            logger.error("Sync aborted: No data fetched.")
            return

        orig_id = ZENODO_CONFIG["original_deposition_id"]
        if not orig_id:
            logger.error("ZENODO_DEPOSITION_ID is missing in environment variables.")
            return

        new_draft_data = create_new_version(orig_id)
        new_depo_id = new_draft_data["id"]
        bucket_url = new_draft_data["links"]["bucket"]

        delete_old_files(new_draft_data)
        upload_file_to_zenodo(bucket_url)
        add_metadata_to_deposition(new_depo_id)

        final = publish_deposition(new_depo_id)

        logger.info("SUCCESS: New version published.")
        logger.info(f"Record Link: {final['links']['record']}")

    except Exception as e:
        logger.error(
            f"FATAL: An error occurred during the sync process: {e}", exc_info=True
        )
    finally:
        logger.info("--- Sync Process Finished ---")


if __name__ == "__main__":
    main()
