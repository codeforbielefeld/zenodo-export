import json
import os
import sys
from datetime import datetime
from pathlib import Path

import requests
from dotenv import load_dotenv
from influxdb_client_3 import InfluxDBClient3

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
    "base_url": os.getenv("ZENODO_BASE_URL", "https://sandbox.zenodo.org"),
    "token": os.getenv("ZENODO_TOKEN"),
}

# SQL Query for InfluxDB (IOx / V3)
INFLUX_QUERY = "SELECT * FROM \"soil\" WHERE time >= now() - interval '1 hour'"

# File settings
FILENAME = f"soil_data_full_export.csv"
OUTPUT_DIR = "./data"
FILE_PATH = os.path.join(OUTPUT_DIR, FILENAME)


def ensure_directory():
    """Ensures the data directory exists."""
    Path(OUTPUT_DIR).mkdir(parents=True, exist_ok=True)


def fetch_influx_data():
    """Fetches data from InfluxDB and saves it to CSV."""
    print(f"--> Fetching data from InfluxDB bucket: {INFLUX_CONFIG['bucket']}...")

    try:
        client = InfluxDBClient3(
            host=INFLUX_CONFIG["url"],
            token=INFLUX_CONFIG["token"],
            org=INFLUX_CONFIG["org"],
            database=INFLUX_CONFIG["bucket"],
        )

        # Execute Query
        reader = client.query(query=INFLUX_QUERY, language="sql")

        # Convert to Pandas and Save
        df = reader.to_pandas()

        if df.empty:
            print("x No data found for the specified time range.")
            return False

        print(f"--> Data fetched: {len(df)} rows. Saving to {FILE_PATH}...")
        df.to_csv(FILE_PATH, index=False)
        return True

    except Exception as e:
        print(f"x Error fetching from InfluxDB: {e}")
        return False


def create_zenodo_deposition():
    """Creates a new empty deposition on Zenodo."""
    print("--> Creating new Zenodo deposition...")
    url = f"{ZENODO_CONFIG['base_url']}/api/deposit/depositions"
    headers = {"Content-Type": "application/json"}
    params = {"access_token": ZENODO_CONFIG["token"]}

    try:
        r = requests.post(url, params=params, json={}, headers=headers)
        r.raise_for_status()
        return r.json()
    except requests.exceptions.RequestException as e:
        print(f"x Error creating deposition: {e}")
        if r is not None:
            print(r.text)
        sys.exit(1)


def upload_file_to_zenodo(bucket_url):
    """Uploads the CSV file to the specific Zenodo bucket."""
    print(f"--> Uploading {FILENAME} to Zenodo...")

    params = {"access_token": ZENODO_CONFIG["token"]}

    # Put request to the bucket URL provided by the deposition
    with open(FILE_PATH, "rb") as fp:
        try:
            r = requests.put(
                f"{bucket_url}/{FILENAME}",
                data=fp,
                params=params,
            )
            r.raise_for_status()
            print("--> Upload successful.")
        except requests.exceptions.RequestException as e:
            print(f"x Error uploading file: {e}")
            sys.exit(1)


def add_metadata_to_deposition(deposition_id):
    """Lädt Metadaten aus einer JSON-Datei und sendet sie an Zenodo."""
    url = f"{ZENODO_CONFIG['base_url']}/api/deposit/depositions/{deposition_id}"
    params = {"access_token": ZENODO_CONFIG["token"]}
    headers = {"Content-Type": "application/json"}

    try:
        with open("metadata.json", "r", encoding="utf-8") as f:
            data = json.load(f)

        # Dynamisches Datum setzen (DataCite Pflichtfeld)
        data["metadata"]["publication_date"] = datetime.now().strftime("%Y-%m-%d")

        # Versionierung hinzufügen
        data["metadata"]["version"] = datetime.now().strftime("%Y.%m.%d")

        r = requests.put(url, params=params, data=json.dumps(data), headers=headers)
        r.raise_for_status()
        print("--> Metadata updated successfully.")
        return r.json()
    except Exception as e:
        print(f"x Error updating metadata: {e}")
        sys.exit(1)


def publish_deposition(deposition_id):
    """Publishes the deposition to Zenodo (Final step)."""
    print("--> Publishing deposition...")

    url = f"{ZENODO_CONFIG['base_url']}/api/deposit/depositions/{deposition_id}/actions/publish"
    params = {"access_token": ZENODO_CONFIG["token"]}

    try:
        r = requests.post(url, params=params)
        r.raise_for_status()
        print("--> Deposition published successfully.")
        return r.json()
    except requests.exceptions.RequestException as e:
        print(f"x Error publishing deposition: {e}")
        if r is not None:
            print(r.text)
        sys.exit(1)


def main():
    ensure_directory()

    # 1. Fetch Data
    success = fetch_influx_data()
    if not success:
        print("Exiting due to data fetch failure.")
        return

    # 2. Create Deposition
    deposition = create_zenodo_deposition()
    deposition_id = deposition["id"]
    bucket_url = deposition["links"]["bucket"]

    print(f"    Deposition ID: {deposition_id}")

    # 3. Upload File
    upload_file_to_zenodo(bucket_url)

    # 4. Add Metadata (Required to make the entry valid)
    add_metadata_to_deposition(deposition_id)

    # 5. Publish
    published_entry = publish_deposition(deposition_id)

    record_url = published_entry["links"]["record"]
    doi = published_entry.get("doi", "DOI not yet assigned")

    print("\n------------------------------------------------")
    print("SUCCESS! RECORD PUBLISHED")
    print(f"DOI: {doi}")
    print(f"View your record here: {record_url}")
    print("------------------------------------------------")


if __name__ == "__main__":
    main()
