# Keep Grafana (optional) — point Grafana at the GCP backends

This previews the "keep your Grafana dashboards, change only the backend" story from the
architecture. It is optional — the pilot already works viewing data in the GCP console.

No Docker needed; Grafana runs as a local binary.

## 1. Install & run Grafana
```bash
brew install grafana
brew services start grafana      # or: grafana server --homepath $(brew --prefix)/share/grafana
# open http://localhost:3000  (default login admin / admin)
```

## 2. Create a read-only service account + key for Grafana
```bash
PROJECT="$(gcloud config get-value project)"
gcloud iam service-accounts create grafana-obs --display-name="Grafana observability reader" --project "$PROJECT"
SA="grafana-obs@${PROJECT}.iam.gserviceaccount.com"
for role in roles/monitoring.viewer roles/logging.viewer roles/cloudtrace.user; do
  gcloud projects add-iam-policy-binding "$PROJECT" --member="serviceAccount:${SA}" --role="$role" >/dev/null
done
gcloud iam service-accounts keys create grafana/grafana-sa-key.json --iam-account "$SA"
echo "key written to grafana/grafana-sa-key.json  (do NOT commit it)"
```

## 3. Add data sources in Grafana
In Grafana → **Connections → Data sources → Add**:

| Signal | Data source | How |
|---|---|---|
| **Metrics** | **Google Cloud Monitoring** (built in, type `stackdriver`) | Auth = *Google JWT File* → upload `grafana-sa-key.json`. Then query metric `pilot/requests`, `pilot/errors`, `pilot/request/latency`. |
| **Logs** | **Google Cloud Logging** (install plugin: `grafana-cli plugins install googlecloud-logging-datasource`) | Same JWT key. Filter `logName="projects/<project>/logs/obs-pilot"`. |
| **Traces** | *(not a native Grafana data source)* | View traces in the **Cloud Trace** console. To get traces *inside* Grafana, add a `googlemanagedprometheus`/Tempo path — switch the collector exporter (see `otel/collector-gcp.yaml`) or use Grafana Cloud Traces. |

`provisioning/datasources/google-cloud.yaml` is a starter you can drop into Grafana's
provisioning dir to wire the metrics data source automatically (edit the key path/project first).

## Why this matters
Teams keep their Grafana muscle memory and dashboards. Only the *backend* changes — from a
legacy, per-GB-licensed logging tool to GCP — while metrics and logs render in the same Grafana
they already use. "Keep Grafana, change the backend," with no per-GB license tax behind it.
