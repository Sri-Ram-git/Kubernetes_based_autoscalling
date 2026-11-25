"""
Zero-Trust Live Telemetry Query & Inspection Script
Extracts raw Prometheus series and calculated metrics, saving raw outputs.
"""
import json
import urllib.parse
import urllib.request
from datetime import datetime, timezone

PROMETHEUS_URL = "http://127.0.0.1:9090"

def query_prometheus(query: str):
    url = f"{PROMETHEUS_URL}/api/v1/query?query={urllib.parse.quote(query)}"
    req = urllib.request.Request(url)
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.loads(resp.read().decode("utf-8"))

def main():
    queries = {
        "raw_requests_counter": 'sample_app_requests_total{namespace="autoscaling-demo"}',
        "rps_rate_1m": 'sum(rate(sample_app_requests_total{namespace="autoscaling-demo", pod=~"sample-web-app-.*"}[1m])) / count(count by (pod) (rate(sample_app_requests_total{namespace="autoscaling-demo", pod=~"sample-web-app-.*"}[1m])))',
        "cpu_usage_raw": 'rate(container_cpu_usage_seconds_total{namespace="autoscaling-demo", pod=~"sample-web-app-.*", container!="POD"}[1m])',
        "cpu_util_prah": 'sum(max by (pod) (rate(container_cpu_usage_seconds_total{namespace="autoscaling-demo", pod=~"sample-web-app-.*", container!="POD"}[1m]))) / (count(count by (pod) (rate(container_cpu_usage_seconds_total{namespace="autoscaling-demo", pod=~"sample-web-app-.*", container!="POD"}[1m]))) * 0.1) * 100',
        "mem_working_set": 'container_memory_working_set_bytes{namespace="autoscaling-demo", pod=~"sample-web-app-.*", container!="POD"}',
        "mem_spec_limit": 'container_spec_memory_limit_bytes{namespace="autoscaling-demo", pod=~"sample-web-app-.*", container!="POD"}',
        "mem_util_prah": 'sum(max by (pod) (container_memory_working_set_bytes{namespace="autoscaling-demo", pod=~"sample-web-app-.*", container!="POD"})) / sum(max by (pod) (container_spec_memory_limit_bytes{namespace="autoscaling-demo", pod=~"sample-web-app-.*", container!="POD"})) * 100'
    }

    results = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "queries": {}
    }

    for name, q in queries.items():
        try:
            data = query_prometheus(q)
            results["queries"][name] = {
                "query": q,
                "status": data.get("status"),
                "resultType": data.get("data", {}).get("resultType"),
                "result": data.get("data", {}).get("result", [])
            }
        except Exception as e:
            results["queries"][name] = {
                "query": q,
                "error": str(e)
            }

    out_file = "verification_evidence/raw_prometheus_telemetry.json"
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2)

    print(f"Results written to {out_file}")
    for k, v in results["queries"].items():
        if "result" in v:
            print(f"{k}: {len(v['result'])} series returned. First value: {v['result'][:1]}")
        else:
            print(f"{k}: ERROR {v.get('error')}")

if __name__ == "__main__":
    main()
