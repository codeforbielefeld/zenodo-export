# Schlankes Python Image als Basis
FROM python:3.11-slim

# Arbeitsverzeichnis im Container
WORKDIR /app

# System-Abhängigkeiten (falls nötig für InfluxDB-Client-Kompilierung)
# RUN apt-get update && apt-get install -y --no-install-recommends \
#     build-essential \
#     && rm -rf /var/lib/apt/lists/*

# Zuerst nur Requirements kopieren (nutzt Docker-Cache effizienter)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Den Rest des Codes kopieren
COPY . .

# Ordner für Daten und Logs erstellen
RUN mkdir -p /app/data

# Das Skript beim Start ausführen
CMD ["python", "zenodo_export_version_update.py"]